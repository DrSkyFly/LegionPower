// SPDX-License-Identifier: GPL-2.0-only
/*
 * Custom power and temperature limits for 82WM/LPCN62WW on Ubuntu 7.0.
 * Read-only BIOS defaults for the three standard profiles.
 * Reads Lenovo capability data, then uses only the documented WMI interface.
 * The two fan tachometers are read-only hwmon channels, independent of mode.
 * The separate firmware full-speed switch is available only in AC Custom.
 * No writes to tachometers, fan tables or EC ports.
 */
#include <linux/acpi.h>
#include <linux/bitmap.h>
#include <linux/capability.h>
#include <linux/device.h>
#include <linux/dmi.h>
#include <linux/hwmon.h>
#include <linux/kobject.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/power_supply.h>
#include <linux/slab.h>
#include <linux/sysfs.h>
#include <linux/unaligned.h>

#define GAMEZONE "887B54E3-DDDC-4B2C-8B88-68A26A8835D0"
#define OTHER    "DC2A8805-3A8C-41BA-A6F7-092E0089CD3B"
#define CAPS00   "362A3AFE-3D96-4665-8530-96DAD5BB300E"
#define CAPS     "7A8F5407-CB67-4D6E-B547-39B3BE018154"
#define STEPS    "91433B17-B7B7-4640-BB40-34C67349FBEC"

#define SMART_FAN_GET 45
#define THERMAL_GET 55
#define GET_FEATURE 17
#define SET_FEATURE 18
#define CUSTOM 0xff
#define CAP_RW 0x07
#define DISCRETE BIT(10)
#define MAX_VALUE 255
#define CPU_TEMP 0x0104ff00
#define GPU_TEMP 0x0203ff00
#define FAN_FULL_SPEED 0x04020000
#define FAN_CAP_INDEX 0x0c
#define PRESET_COUNT 3

struct power_cap {
	u32 id, flags, def, step, low, high;
};

struct power_feature {
	const char *name;
	u32 id;
	u8 index;
	struct power_cap cap;
	struct kobject *obj;
	bool preset_only;
	bool custom;
	u32 presets[PRESET_COUNT];
};

/*
 * WQA8 indexes are specific to this firmware. Each returned ID and both
 * access flags must match. Dynamic Boost may legitimately read back as 0.
 */
static struct power_feature features[] = {
	{ "ppt_cpu_cl",       0x0106ff00, 0x1c },
	{ "gpu_nv_ppab",      0x0201ff00, 0x26 },
	{ "gpu_nv_ctgp",      0x0202ff00, 0x2b },
	{ "gpu_nv_ac_offset", 0x0204ff00, 0x35 },
	{ "gpu_nv_cpu_boost", 0x020bff00, 0x44 },
	{ "cpu_temp",         CPU_TEMP,   0x12 },
	{ "gpu_temp",         GPU_TEMP,   0x30 },
	/* Native kernel 7.0 already implements Custom for these three. */
	{ "ppt_pl1_spl",      0x0102ff00, 0x08, .preset_only = true },
	{ "ppt_pl2_sppt",     0x0101ff00, 0x03, .preset_only = true },
	{ "ppt_pl3_fppt",     0x0103ff00, 0x0d, .preset_only = true },
};

static DEFINE_MUTEX(power_lock);
static struct kobject *power_root;

static int query_words(const char *guid, u8 index, u32 *words, size_t count)
{
	struct acpi_buffer out = { ACPI_ALLOCATE_BUFFER, NULL };
	union acpi_object *obj;
	acpi_status status;
	int err = -EIO;
	size_t i;

	status = wmi_query_block(guid, index, &out);
	obj = out.pointer;
	if (ACPI_SUCCESS(status) && obj && obj->type == ACPI_TYPE_BUFFER &&
	    obj->buffer.length == count * sizeof(u32) && obj->buffer.pointer) {
		for (i = 0; i < count; ++i)
			words[i] = get_unaligned_le32(obj->buffer.pointer + i * sizeof(u32));
		err = 0;
	}
	kfree(obj);
	return err;
}

static int method(const char *guid, u32 id, __le32 *args, size_t bytes, u32 *value)
{
	struct acpi_buffer in = { bytes, args };
	struct acpi_buffer out = { ACPI_ALLOCATE_BUFFER, NULL };
	union acpi_object *obj;
	acpi_status status;
	int err = 0;

	status = wmi_evaluate_method(guid, 0, id, &in, &out);
	obj = out.pointer;
	if (ACPI_FAILURE(status)) {
		err = -EIO;
	} else if (value) {
		if (obj && obj->type == ACPI_TYPE_INTEGER && obj->integer.value <= U32_MAX)
			*value = obj->integer.value;
		else if (obj && obj->type == ACPI_TYPE_BUFFER && obj->buffer.length >= 4 &&
			 obj->buffer.pointer)
			*value = get_unaligned_le32(obj->buffer.pointer);
		else
			err = -ENODATA;
	}
	kfree(obj);
	return err;
}

/* LPCN62WW WQA7 entries 13/14. Keep even the IDs out of the writable
 * features[] table. WMB5 GET already converts the EC count to RPM.
 */
static const u32 tach_ids[] = { 0x04030001, 0x04030002 };
static bool tach_present[ARRAY_SIZE(tach_ids)];
static struct device *tach_parent;
static struct device *tach_hwmon;

static umode_t tach_visible(const void *data, enum hwmon_sensor_types type,
			    u32 attr, int channel)
{
	if (type != hwmon_fan || channel < 0 || channel >= ARRAY_SIZE(tach_ids) ||
	    !tach_present[channel])
		return 0;
	return attr == hwmon_fan_input || attr == hwmon_fan_label ? 0444 : 0;
}

static int tach_label(struct device *dev, enum hwmon_sensor_types type,
		      u32 attr, int channel, const char **str)
{
	if (attr != hwmon_fan_label || !tach_visible(NULL, type, attr, channel))
		return -EOPNOTSUPP;
	*str = channel ? "GPU" : "CPU";
	return 0;
}

static int tach_read(struct device *dev, enum hwmon_sensor_types type,
		     u32 attr, int channel, long *val)
{
	__le32 id;
	u32 rpm;
	int err;

	if (attr != hwmon_fan_input || !tach_visible(NULL, type, attr, channel))
		return -EOPNOTSUPP;
	id = cpu_to_le32(tach_ids[channel]);
	mutex_lock(&power_lock);
	err = method(OTHER, GET_FEATURE, &id, sizeof(id), &rpm);
	mutex_unlock(&power_lock);
	if (err)
		return err;
	/* A stopped fan is valid. Discard invalid or sentinel responses. */
	if (rpm > 12000 || rpm % 100)
		return -ENODATA;
	*val = rpm;
	return 0;
}

static const struct hwmon_ops tach_ops = {
	.is_visible = tach_visible,
	.read = tach_read,
	.read_string = tach_label,
};

static const struct hwmon_channel_info * const tach_channels[] = {
	HWMON_CHANNEL_INFO(fan, HWMON_F_INPUT | HWMON_F_LABEL,
			   HWMON_F_INPUT | HWMON_F_LABEL),
	NULL,
};

static const struct hwmon_chip_info tach_chip = {
	.ops = &tach_ops,
	.info = tach_channels,
};

static void unregister_tachometers(void)
{
	if (tach_hwmon) {
		hwmon_device_unregister(tach_hwmon);
		tach_hwmon = NULL;
	}
	if (tach_parent) {
		root_device_unregister(tach_parent);
		tach_parent = NULL;
	}
}

static void register_tachometers(void)
{
	int n = wmi_instance_count(CAPS00);
	bool any = false;
	size_t i;

	for (i = 0; i < ARRAY_SIZE(tach_ids); i++) {
		u32 row[3];
		int index = 0x0d + i;

		tach_present[i] = index < n &&
			!query_words(CAPS00, index, row, ARRAY_SIZE(row)) &&
			row[0] == tach_ids[i] && (row[1] & 3) == 3 && row[2] == 1;
		any |= tach_present[i];
	}
	if (!any)
		return;
	tach_parent = root_device_register("legion_power_extra");
	if (IS_ERR(tach_parent)) {
		tach_parent = NULL;
		return;
	}
	tach_hwmon = hwmon_device_register_with_info(tach_parent, "legion_power",
						      NULL, &tach_chip, NULL);
	if (IS_ERR(tach_hwmon)) {
		tach_hwmon = NULL;
		unregister_tachometers();
	}
}

/* The firmware advertises a scalar step of 1 even for discrete GPU limits.
 * Derive a step only if the actual WQAA table forms a complete progression.
 */
static int discrete_range(struct power_cap *cap)
{
	DECLARE_BITMAP(values, MAX_VALUE + 1) = { 0 };
	int n = wmi_instance_count(STEPS);
	unsigned int first, second, last, step;
	u32 row[2];
	int i;

	if (n < 2 || n > U8_MAX)
		return -ENODATA;
	for (i = 0; i < n; ++i) {
		if (query_words(STEPS, i, row, ARRAY_SIZE(row)))
			return -EIO;
		if (row[0] == cap->id && row[1] >= cap->low && row[1] <= cap->high)
			__set_bit(row[1], values);
	}
	first = find_first_bit(values, MAX_VALUE + 1);
	last = find_last_bit(values, MAX_VALUE + 1);
	if (first >= last || last > MAX_VALUE)
		return -ENODATA;
	second = find_next_bit(values, MAX_VALUE + 1, first + 1);
	step = second - first;
	for (i = first; i <= last; ++i) {
		if (!!test_bit(i, values) != ((i - first) % step == 0))
			return -EINVAL;
	}
	cap->low = first;
	cap->high = last;
	cap->step = step;
	return 0;
}

static bool accepts(const struct power_cap *cap, u32 value)
{
	return value >= cap->low && value <= cap->high && cap->step &&
	       !((value - cap->low) % cap->step);
}

static bool sane_bounds(u32 id, u32 low, u32 high)
{
	if (low > high || high > MAX_VALUE)
		return false;
	/* Hard ceilings come from this exact BIOS's WQA8 tables. */
	if (id == CPU_TEMP)
		return low >= 85 && high <= 100;
	if (id == GPU_TEMP)
		return low >= 75 && high <= 87;
	return true;
}

/*
 * The three preceding WQA8 slots on this board are quiet, balanced and
 * performance, in that order. WMB5's GET on this firmware has no mode byte
 * and can return the stored Custom settings in ALL profiles. Do not use it
 * for the standard profile view. Step zero is legal on a read-only preset.
 */
static bool collect_presets(struct power_feature *f)
{
	unsigned int i;
	bool any = false;

	for (i = 0; i < PRESET_COUNT; ++i) {
		u32 row[6], id = (f->id & 0xffff00ff) | ((i + 1) << 8);

		f->presets[i] = U32_MAX;
		if (f->index < PRESET_COUNT ||
		    query_words(CAPS, f->index - PRESET_COUNT + i, row, ARRAY_SIZE(row)))
			continue;
		if (row[0] != id || !(row[1] & BIT(0)) ||
		    !sane_bounds(f->id, row[4], row[5]) ||
		    row[2] < row[4] || row[2] > row[5])
			continue;
		f->presets[i] = row[2];
		any = true;
	}
	return any;
}

static int read_cap(const struct power_feature *f, struct power_cap *cap)
{
	u32 row[6];
	int err;

	err = query_words(CAPS, f->index, row, ARRAY_SIZE(row));
	if (err)
		return err;
	*cap = (struct power_cap){row[0], row[1], row[2], row[3], row[4], row[5]};
	if (f->preset_only || cap->id != f->id || (cap->flags & CAP_RW) != CAP_RW ||
	    cap->low >= cap->high || !sane_bounds(f->id, cap->low, cap->high))
		return -EINVAL;
	if (cap->flags & DISCRETE) {
		err = discrete_range(cap);
		if (err)
			return err;
	}
	if (!accepts(cap, cap->def) || !accepts(cap, cap->high))
		return -EINVAL;
	return 0;
}

/* WQA8 includes the profile byte. WMB5 on LPCN62WW requires that byte cleared. */
static int get_limit(const struct power_feature *f, u32 *result)
{
	__le32 id = cpu_to_le32(f->id & 0xffff00ff);
	int err = method(OTHER, GET_FEATURE, &id, sizeof(id), result);

	if (err)
		return err;
	return sane_bounds(f->id, *result, *result) ? 0 : -ERANGE;
}

static int check_custom(void)
{
	u32 mode;
	int err;

	if (power_supply_is_system_supplied() <= 0)
		return -ENOLINK;
	/* A request for Custom and the active thermal mode can differ on DC. */
	err = method(GAMEZONE, SMART_FAN_GET, NULL, 0, &mode);
	if (err || mode != CUSTOM)
		return err ?: -EBUSY;
	err = method(GAMEZONE, THERMAL_GET, NULL, 0, &mode);
	if (err || mode != CUSTOM)
		return err ?: -EBUSY;
	return 0;
}

/* WQA7 slot 12 is a boolean, unlike the two RPM channels that follow it.
 * Only the firmware can choose RPM or the automatic curve. */
static bool has_full_speed(void)
{
	u32 row[3];

	return wmi_instance_count(CAPS00) > FAN_CAP_INDEX &&
		!query_words(CAPS00, FAN_CAP_INDEX, row, ARRAY_SIZE(row)) &&
		row[0] == FAN_FULL_SPEED && row[1] == CAP_RW && row[2] == 0;
}

static int get_full_speed(u32 *value)
{
	__le32 id = cpu_to_le32(FAN_FULL_SPEED);
	int err = method(OTHER, GET_FEATURE, &id, sizeof(id), value);

	if (err)
		return err;
	return *value <= 1 ? 0 : -ENODATA;
}

static ssize_t full_speed_show(struct kobject *obj, struct kobj_attribute *attr, char *buf)
{
	u32 value;
	int err;

	mutex_lock(&power_lock);
	err = get_full_speed(&value);
	mutex_unlock(&power_lock);
	return err ? err : sysfs_emit(buf, "%u\n", value);
}

static ssize_t full_speed_store(struct kobject *obj, struct kobj_attribute *attr,
				const char *buf, size_t count)
{
	__le32 args[2];
	u32 value, old, result;
	int err;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	if ((count != 1 && (count != 2 || buf[1] != '\n')) ||
	    (buf[0] != '0' && buf[0] != '1'))
		return -EINVAL;
	value = buf[0] - '0';
	mutex_lock(&power_lock);
	if (!has_full_speed()) {
		err = -ENODEV;
		goto out;
	}
	err = check_custom();
	if (err)
		goto out;
	err = get_full_speed(&old);
	if (err || old == value)
		goto out;
	args[0] = cpu_to_le32(FAN_FULL_SPEED);
	args[1] = cpu_to_le32(value);
	err = method(OTHER, SET_FEATURE, args, sizeof(args), &result);
	if (!err && result)
		err = -EIO;
	/* Userspace waits for readback. The tachometers take longer to settle. */
out:
	mutex_unlock(&power_lock);
	return err ? err : (ssize_t)count;
}

static struct kobj_attribute fan_switch =
	__ATTR(fan_full_speed, 0644, full_speed_show, full_speed_store);
static bool fan_switch_present;

static struct power_feature *lookup(const struct kobject *obj)
{
	size_t i;

	for (i = 0; i < ARRAY_SIZE(features); ++i)
		if (features[i].obj == obj)
			return &features[i];
	return NULL;
}

static ssize_t preset_show(struct kobject *obj, struct kobj_attribute *attr, char *buf)
{
	struct power_feature *f = lookup(obj);
	unsigned int index;

	if (!f)
		return -ENODEV;
	if (!strcmp(attr->attr.name, "profile_low_power"))
		index = 0;
	else if (!strcmp(attr->attr.name, "profile_balanced"))
		index = 1;
	else if (!strcmp(attr->attr.name, "profile_performance"))
		index = 2;
	else
		return -EINVAL;
	if (f->presets[index] == U32_MAX)
		return -ENODATA;
	return sysfs_emit(buf, "%u\n", f->presets[index]);
}

static ssize_t limit_show(struct kobject *obj, struct kobj_attribute *attr, char *buf)
{
	struct power_feature *f = lookup(obj);
	const char *name = attr->attr.name;
	u32 value;
	int err;

	if (!f || !f->custom)
		return -ENODEV;
	if (!strcmp(name, "type"))
		return sysfs_emit(buf, "integer\n");
	if (!strcmp(name, "min_value"))
		value = f->cap.low;
	else if (!strcmp(name, "max_value"))
		value = f->cap.high;
	else if (!strcmp(name, "default_value"))
		value = f->cap.def;
	else if (!strcmp(name, "scalar_increment"))
		value = f->cap.step;
	else {
		mutex_lock(&power_lock);
		err = get_limit(f, &value);
		mutex_unlock(&power_lock);
		if (err)
			return err;
	}
	return sysfs_emit(buf, "%u\n", value);
}

static ssize_t limit_store(struct kobject *obj, struct kobj_attribute *attr,
			   const char *buf, size_t count)
{
	struct power_feature *f = lookup(obj);
	struct power_cap cap;
	__le32 args[2];
	u32 value, old;
	int err;

	if (!f || !f->custom || f->preset_only || !capable(CAP_SYS_ADMIN))
		return -EPERM;
	if (kstrtou32(buf, 10, &value) || !accepts(&f->cap, value))
		return -ERANGE;
	mutex_lock(&power_lock);
	err = read_cap(f, &cap);
	if (err)
		goto out;
	if (memcmp(&cap, &f->cap, sizeof(cap))) {
		err = -ESTALE;
		goto out;
	}
	err = get_limit(f, &old);
	if (err)
		goto out;
	if (!accepts(&cap, old)) {
		err = -ERANGE;
		goto out;
	}
	err = check_custom();
	if (err || old == value)
		goto out;
	args[0] = cpu_to_le32(f->id & 0xffff00ff);
	args[1] = cpu_to_le32(value);
	err = method(OTHER, SET_FEATURE, args, sizeof(args), NULL);
	/* Userspace waits for firmware settling, verifies and handles rollback. */
out:
	mutex_unlock(&power_lock);
	return err ? err : (ssize_t)count;
}

static struct kobj_attribute files[] = {
	__ATTR(current_value, 0644, limit_show, limit_store),
	__ATTR(default_value, 0444, limit_show, NULL),
	__ATTR(min_value, 0444, limit_show, NULL),
	__ATTR(max_value, 0444, limit_show, NULL),
	__ATTR(scalar_increment, 0444, limit_show, NULL),
	__ATTR(type, 0444, limit_show, NULL),
	__ATTR(profile_low_power, 0444, preset_show, NULL),
	__ATTR(profile_balanced, 0444, preset_show, NULL),
	__ATTR(profile_performance, 0444, preset_show, NULL),
};
static struct attribute *attrs[ARRAY_SIZE(files) + 1];
static const struct attribute_group group = { .attrs = attrs };
static const struct attribute_group profiles = {
	.attrs = &attrs[ARRAY_SIZE(files) - PRESET_COUNT],
};

static void remove_power_files(void)
{
	size_t i;

	unregister_tachometers();
	if (fan_switch_present) {
		sysfs_remove_file(power_root, &fan_switch.attr);
		fan_switch_present = false;
	}
	for (i = 0; i < ARRAY_SIZE(features); ++i) {
		if (!features[i].obj)
			continue;
		sysfs_remove_group(features[i].obj, features[i].custom ? &group : &profiles);
		kobject_put(features[i].obj);
		features[i].obj = NULL;
	}
	kobject_put(power_root);
}

static int __init extra_init(void)
{
	int err, count = 0, n;
	size_t i;

	if (!dmi_match(DMI_SYS_VENDOR, "LENOVO") ||
	    !dmi_match(DMI_PRODUCT_NAME, "82WM") ||
	    !dmi_match(DMI_BIOS_VERSION, "LPCN62WW") ||
	    !wmi_has_guid(GAMEZONE) || !wmi_has_guid(OTHER))
		return -ENODEV;
	n = wmi_instance_count(CAPS);
	if (n <= 0)
		return -ENODEV;
	power_root = kobject_create_and_add("legion_power_extra", kernel_kobj);
	if (!power_root)
		return -ENOMEM;
	for (i = 0; i < ARRAY_SIZE(files); ++i)
		attrs[i] = &files[i].attr;
	for (i = 0; i < ARRAY_SIZE(features); ++i) {
		struct power_feature *f = &features[i];

		if (f->index >= n)
			continue;
		f->custom = !f->preset_only && !read_cap(f, &f->cap);
		if (!collect_presets(f) && !f->custom)
			continue;
		f->obj = kobject_create_and_add(f->name, power_root);
		if (!f->obj) {
			err = -ENOMEM;
			goto fail;
		}
		err = sysfs_create_group(f->obj, f->custom ? &group : &profiles);
		if (err) {
			kobject_put(f->obj);
			f->obj = NULL;
			goto fail;
		}
		++count;
	}
	if (count) {
		if (has_full_speed()) {
			err = sysfs_create_file(power_root, &fan_switch.attr);
			if (err)
				goto fail;
			fan_switch_present = true;
		}
		register_tachometers();
		return 0;
	}
	err = -ENODEV;
fail:
	remove_power_files();
	return err;
}

module_init(extra_init);
module_exit(remove_power_files);
MODULE_DESCRIPTION("Lenovo 82WM profiles, limits, fan RPM and full-speed switch for Ubuntu 7.0");
MODULE_LICENSE("GPL");
MODULE_VERSION("0.4.0");
