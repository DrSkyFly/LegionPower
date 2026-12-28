// SPDX-License-Identifier: GPL-2.0-only
/*
 * Lenovo Legion WMI power controls. Port of the capability-ID logic in
 * Linux v7.2 drivers/platform/x86/lenovo/{wmi-other.c,wmi-capdata.h}.
 * This companion uses exported WMI calls and its own sysfs directory.
 * It never binds the WMI devices owned by GameZone and Other Mode.
 * Only enumerated power, duration and temperature features are eligible.
 * No EC ports, raw commands, fan targets, GPU modes or clock controls.
 */
#include <linux/acpi.h>
#include <linux/ctype.h>
#include <linux/version.h>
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
#define MAX_VALUE 500
#define CPU_TEMP 0x0104ff00
#define GPU_TEMP 0x0203ff00
#define FAN_FULL_SPEED 0x04020000
#define PRESET_COUNT 3
#define MODE_MASK 0x0000ff00
#define MODELESS(id) ((id) & ~MODE_MASK)
#define READABLE (BIT(0) | BIT(1))
#define MODELESS_SLOT 3
#define CUSTOM_SLOT 4
#define SLOT_COUNT 5
#define ABSENT (-1)
#define DUPLICATE (-2)

struct power_cap {
	u32 id, flags, def, step, low, high;
};

struct power_feature {
	const char *name;
	u32 id; /* canonical Custom ID, including the low byte (cross-load type) */
	int slot[SLOT_COUNT];
	struct power_cap cap;
	struct kobject *obj;
	bool custom;
	u32 value_id; /* confirmed GET/SET mode, independent of the capability ID */
	u32 presets[PRESET_COUNT];
};

/* Linux v7.2 tunable_attr_01: device / feature / mode / type.
 * Never derive writable commands from unknown firmware records.
 */
static struct power_feature features[] = {
	{ "ppt_cpu_cl",       0x0106ff00 },
	{ "gpu_nv_ppab",      0x0201ff00 },
	{ "gpu_nv_ctgp",      0x0202ff00 },
	{ "gpu_nv_ac_offset", 0x0204ff00 },
	{ "gpu_nv_cpu_boost", 0x020bff00 },
	{ "cpu_temp",         CPU_TEMP },
	{ "gpu_temp",         GPU_TEMP },
	{ "ppt_pl1_spl",      0x0102ff00 },
	{ "ppt_pl2_sppt",     0x0101ff00 },
	{ "ppt_pl3_fppt",     0x0103ff00 },
	{ "ppt_pl4_ipl",      0x0109ff00 },
	{ "ppt_pl1_apu_spl",  0x0105ff00 },
	{ "ppt_pl1_tau",      0x0107ff00 },
	{ "ppt_pl1_spl_cl",   0x0102ff01 },
	{ "ppt_pl2_sppt_cl",  0x0101ff01 },
	{ "ppt_pl3_fppt_cl",  0x0103ff01 },
	{ "ppt_pl4_ipl_cl",   0x0109ff01 },
	{ "gpu_nv_bpl",       0x020aff00 },
};

static bool lpcn62;
static DEFINE_MUTEX(power_lock);
static struct kobject *power_root;

/* Match a complete DMI token such as 16IRX8H, AHP9, 16AFR10H or Gen 10.
 * A model name gates the backport. The firmware alone describes its limits.
 */
static bool legion_product(const char *s)
{
	bool legion = false;

	if (!s)
		return false;
	while (*s) {
		const char *p;
		int letters = 0;

		while (*s && !isalnum(*s))
			s++;
		if (!*s)
			break;
		p = s;
		while (isalnum(*s))
			s++;
		if (s - p == 6 && !strncasecmp(p, "Legion", 6)) {
			legion = true;
			continue;
		}
		if (!legion)
			continue;
		if (s - p == 2 && !strncasecmp(p, "Go", 2))
			return false;
		if (!strncasecmp(p, "Gen", 3)) {
			p += 3;
			while (isspace(*p))
				p++;
			if (p > s) {
				s = p;
				while (isalnum(*s))
					s++;
			}
		} else {
			if (s - p >= 2 && isdigit(p[0]) && isdigit(p[1]))
				p += 2;
			if (toupper(*p) != 'A' && toupper(*p) != 'I')
				continue;
			while (p < s && isalpha(*p)) {
				p++;
				letters++;
			}
			if (letters < 3 || letters > 4)
				continue;
		}
		if (*p == '8' || *p == '9')
			p++;
		else if (*p == '1' && p[1] == '0')
			p += 2;
		else
			continue;
		if (s - p <= 2) {
			while (p < s && isalpha(*p))
				p++;
			if (p == s)
				return true;
		}
	}
	return false;
}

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

/* v7.2 uses a pair of words, even for GET. Keep the known one-word
 * request for the already validated 82WM firmware.
 */
static int read_feature(u32 id, u32 *value)
{
	__le32 args[2] = { cpu_to_le32(id), 0 };

	return method(OTHER, GET_FEATURE, args, lpcn62 ? sizeof(args[0]) : sizeof(args), value);
}

/* Read-only tachometers. No assumption about which fan cools which chip
 * on another model. The Lenovo WMI getter already returns actual RPM.
 */
static const u32 tach_ids[] = { 0x04030001, 0x04030002, 0x04030003, 0x04030004 };
static int full_speed_slot = ABSENT;
static bool tach_present[ARRAY_SIZE(tach_ids)];
static struct device *tach_parent;
static struct device *tach_hwmon;

static umode_t tach_visible(const void *data, enum hwmon_sensor_types type,
			    u32 attr, int channel)
{
	if (type != hwmon_fan || channel < 0 || channel >= ARRAY_SIZE(tach_ids) ||
	    !tach_present[channel])
		return 0;
	if (attr == hwmon_fan_label)
		return lpcn62 && channel < 2 ? 0444 : 0;
	return attr == hwmon_fan_input ? 0444 : 0;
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
	u32 rpm;
	int err;

	if (attr != hwmon_fan_input || !tach_visible(NULL, type, attr, channel))
		return -EOPNOTSUPP;
	mutex_lock(&power_lock);
	err = read_feature(tach_ids[channel], &rpm);
	mutex_unlock(&power_lock);
	if (err)
		return err;
	/* A stopped fan is valid. Discard invalid or sentinel responses. */
	if (rpm > 30000 || (lpcn62 && (rpm > 12000 || rpm % 100)))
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
			   HWMON_F_INPUT | HWMON_F_LABEL,
			   HWMON_F_INPUT, HWMON_F_INPUT),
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
	bool seen[ARRAY_SIZE(tach_ids)] = { false };
	bool any = false;
	size_t i;
	int index;

	memset(tach_present, 0, sizeof(tach_present));
	full_speed_slot = ABSENT;
	if (n <= 0 || n > U8_MAX)
		return;
	for (index = 0; index < n; index++) {
		u32 row[3];

		if (query_words(CAPS00, index, row, ARRAY_SIZE(row)))
			continue;
		if (row[0] == FAN_FULL_SPEED) {
			full_speed_slot = full_speed_slot == ABSENT ? index : DUPLICATE;
			continue;
		}
		for (i = 0; i < ARRAY_SIZE(tach_ids); i++) {
			if (row[0] != tach_ids[i])
				continue;
			tach_present[i] = !seen[i] && (row[1] & READABLE) == READABLE &&
					  (!lpcn62 || (i < 2 && row[2] == 1));
			seen[i] = true;
		}
	}
	for (i = 0; i < ARRAY_SIZE(tach_ids); i++)
		any |= tach_present[i];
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
	if (low > high || high > (lpcn62 ? 255 : MAX_VALUE))
		return false;
	if (id == CPU_TEMP)
		return lpcn62 ? low >= 85 && high <= 100 : low > 0 && high <= 125;
	if (id == GPU_TEMP)
		return lpcn62 ? low >= 75 && high <= 87 : low > 0 && high <= 125;
	return true;
}

/* Index CAP01 once, by all four bytes. A duplicate makes only that slot
 * unusable. A profile row is never evidence that Custom can write the ID.
 */
static void index_caps(int count)
{
	size_t i;
	int index, slot;

	for (i = 0; i < ARRAY_SIZE(features); i++) {
		struct power_feature *f = &features[i];

		for (slot = 0; slot < SLOT_COUNT; slot++)
			f->slot[slot] = ABSENT;
		f->value_id = 0;
	}
	for (index = 0; index < count; index++) {
		u32 row[6], mode;

		if (query_words(CAPS, index, row, ARRAY_SIZE(row)))
			continue;
		mode = (row[0] & MODE_MASK) >> 8;
		if (mode == CUSTOM)
			slot = CUSTOM_SLOT;
		else if (!mode)
			slot = MODELESS_SLOT;
		else if (mode <= PRESET_COUNT)
			slot = mode - 1;
		else
			continue;
		for (i = 0; i < ARRAY_SIZE(features); i++) {
			struct power_feature *f = &features[i];

			if (MODELESS(row[0]) != MODELESS(f->id))
				continue;
			f->slot[slot] = f->slot[slot] == ABSENT ? index : DUPLICATE;
			break;
		}
	}
}

/* Read defaults from the actual mode rows, regardless of enumeration
 * order. A value obtained with a modeless GET may still be Custom.
 */
static bool collect_presets(struct power_feature *f)
{
	unsigned int i;
	bool any = false;

	for (i = 0; i < PRESET_COUNT; ++i) {
		u32 row[6], id = MODELESS(f->id) | ((i + 1) << 8);

		f->presets[i] = U32_MAX;
		if (f->slot[i] < 0 ||
		    query_words(CAPS, f->slot[i], row, ARRAY_SIZE(row)))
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
	u32 row[6], expected = f->id;
	int err, idx = f->slot[CUSTOM_SLOT];

	/* Like 7.2, prefer Custom to an unqualified capability. Do not
	 * bypass a present but invalid, ambiguous or read-only Custom row.
	 */
	if (idx == ABSENT) {
		idx = f->slot[MODELESS_SLOT];
		expected = MODELESS(f->id);
	}
	if (idx < 0)
		return -ENODATA;
	err = query_words(CAPS, idx, row, ARRAY_SIZE(row));
	if (err)
		return err;
	*cap = (struct power_cap){row[0], row[1], row[2], row[3], row[4], row[5]};
	if (cap->id != expected || (cap->flags & READABLE) != READABLE ||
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

/* Port of lwmi_attr_01_is_supported(): CAP01 and current_value can use
 * different mode bytes. Probe GET only, never SET. A zero is both a valid
 * boost and the sentinel returned by some unsupported GETs. Without a
 * previously confirmed address only display it, never guess a write ID.
 * LPCN62WW is known to use only mode 0, including for zero-valued limits.
 * Called under power_lock.
 */
static int get_limit(struct power_feature *f, u32 *result)
{
	const u32 ids[] = { f->id, MODELESS(f->id) };
	u32 value;
	bool zero = false;
	size_t i;
	int err;

	if (lpcn62)
		f->value_id = MODELESS(f->id);
	if (f->value_id) {
		err = read_feature(f->value_id, result);
		if (err)
			return err;
		return accepts(&f->cap, *result) ? 0 : -ERANGE;
	}

	err = method(GAMEZONE, SMART_FAN_GET, NULL, 0, &value);
	if (err || value != CUSTOM)
		return err ?: -EBUSY;
	for (i = 0; i < ARRAY_SIZE(ids); i++) {
		err = read_feature(ids[i], &value);
		if (err)
			continue;
		if (!value) {
			zero = true;
			continue;
		}
		if (!accepts(&f->cap, value))
			continue;
		f->value_id = ids[i];
		*result = value;
		return 0;
	}
	if (zero && accepts(&f->cap, 0)) {
		*result = 0;
		return 0;
	}
	return -ENODATA;
}

static int check_custom(void)
{
	u32 mode;
	int err;

	if (power_supply_is_system_supplied() <= 0)
		return -ENOLINK;
	/* Linux v7.2 GameZone uses the SmartFan getter on all supported models. */
	err = method(GAMEZONE, SMART_FAN_GET, NULL, 0, &mode);
	if (err || mode != CUSTOM)
		return err ?: -EBUSY;
	/* Only the verified board has a known second active-mode getter. */
	if (!lpcn62)
		return 0;
	err = method(GAMEZONE, THERMAL_GET, NULL, 0, &mode);
	if (err || mode != CUSTOM)
		return err ?: -EBUSY;
	return 0;
}

/* Full-speed policy is not a generic WMI power limit. Keep the verified
 * board, BIOS and kernel guard. Never set fan target RPM on other devices.
 */
static bool has_full_speed(void)
{
	u32 row[3];

	return lpcn62 && LINUX_VERSION_CODE >= KERNEL_VERSION(7, 0, 0) &&
		LINUX_VERSION_CODE < KERNEL_VERSION(7, 1, 0) && full_speed_slot >= 0 &&
		wmi_instance_count(CAPS00) > full_speed_slot &&
		!query_words(CAPS00, full_speed_slot, row, ARRAY_SIZE(row)) &&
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
		if (obj && features[i].obj == obj)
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
	else if (!strcmp(name, "write_ready")) {
		mutex_lock(&power_lock);
		value = f->value_id && (f->cap.flags & CAP_RW) == CAP_RW;
		mutex_unlock(&power_lock);
	} else {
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

	if (!f || !f->custom || (f->cap.flags & CAP_RW) != CAP_RW || !capable(CAP_SYS_ADMIN))
		return -EPERM;
	if (memchr(buf, 0, count) || kstrtou32(buf, 10, &value) || !accepts(&f->cap, value))
		return -ERANGE;
	mutex_lock(&power_lock);
	err = read_cap(f, &cap);
	if (err)
		goto out;
	if ((cap.flags & CAP_RW) != CAP_RW) {
		err = -EINVAL;
		goto out;
	}
	if (memcmp(&cap, &f->cap, sizeof(cap))) {
		err = -ESTALE;
		goto out;
	}
	err = get_limit(f, &old);
	if (err)
		goto out;
	if (!f->value_id) {
		err = -EOPNOTSUPP;
		goto out;
	}
	if (!accepts(&cap, old)) {
		err = -ERANGE;
		goto out;
	}
	err = check_custom();
	if (err || old == value)
		goto out;
	args[0] = cpu_to_le32(f->value_id);
	args[1] = cpu_to_le32(value);
	err = method(OTHER, SET_FEATURE, args, sizeof(args), NULL);
	/* Userspace waits for firmware settling, verifies and handles rollback. */
out:
	mutex_unlock(&power_lock);
	return err ? err : (ssize_t)count;
}

enum {
	CURRENT_VALUE,
	DEFAULT_VALUE,
	MIN_VALUE,
	HIGH_VALUE,
	INCREMENT,
	VALUE_TYPE,
	FIRST_PRESET,
	WRITE_READY = FIRST_PRESET + PRESET_COUNT,
};

static struct kobj_attribute files[] = {
	[CURRENT_VALUE] = __ATTR(current_value, 0644, limit_show, limit_store),
	[DEFAULT_VALUE] = __ATTR(default_value, 0444, limit_show, NULL),
	[MIN_VALUE] = __ATTR(min_value, 0444, limit_show, NULL),
	[HIGH_VALUE] = __ATTR(max_value, 0444, limit_show, NULL),
	[INCREMENT] = __ATTR(scalar_increment, 0444, limit_show, NULL),
	[VALUE_TYPE] = __ATTR(type, 0444, limit_show, NULL),
	[FIRST_PRESET] = __ATTR(profile_low_power, 0444, preset_show, NULL),
	__ATTR(profile_balanced, 0444, preset_show, NULL),
	__ATTR(profile_performance, 0444, preset_show, NULL),
	[WRITE_READY] = __ATTR(write_ready, 0444, limit_show, NULL),
};
static struct attribute *attrs[ARRAY_SIZE(files) + 1];
static umode_t power_visible(struct kobject *obj, struct attribute *attr, int index)
{
	struct power_feature *f = lookup(obj);

	if (!f)
		return 0;
	if (index >= FIRST_PRESET && index < FIRST_PRESET + PRESET_COUNT)
		return f->presets[index - FIRST_PRESET] == U32_MAX ? 0 : 0444;
	if (!f->custom)
		return 0;
	return index == CURRENT_VALUE && (f->cap.flags & CAP_RW) == CAP_RW ? 0644 : 0444;
}

static const struct attribute_group group = {
	.attrs = attrs,
	.is_visible = power_visible,
};

static ssize_t abi_show(struct kobject *obj, struct kobj_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "1\n");
}

static struct kobj_attribute abi = __ATTR(abi_version, 0444, abi_show, NULL);
static bool abi_present;

static void remove_power_files(void)
{
	size_t i;

	if (abi_present) {
		sysfs_remove_file(power_root, &abi.attr);
		abi_present = false;
	}
	unregister_tachometers();
	if (fan_switch_present) {
		sysfs_remove_file(power_root, &fan_switch.attr);
		fan_switch_present = false;
	}
	for (i = 0; i < ARRAY_SIZE(features); ++i) {
		if (!features[i].obj)
			continue;
		sysfs_remove_group(features[i].obj, &group);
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
	    !wmi_has_guid(GAMEZONE) || !wmi_has_guid(OTHER) || !wmi_has_guid(CAPS))
		return -ENODEV;
	lpcn62 = dmi_match(DMI_PRODUCT_NAME, "82WM") &&
		  dmi_match(DMI_BIOS_VERSION, "LPCN62WW");
	if (!lpcn62 && !legion_product(dmi_get_system_info(DMI_PRODUCT_VERSION)) &&
	    !legion_product(dmi_get_system_info(DMI_PRODUCT_FAMILY)) &&
	    !legion_product(dmi_get_system_info(DMI_PRODUCT_NAME)))
		return -ENODEV;
	n = wmi_instance_count(CAPS);
	if (n <= 0 || n > U8_MAX)
		return -ENODEV;
	index_caps(n);
	power_root = kobject_create_and_add("legion_power_extra", kernel_kobj);
	if (!power_root)
		return -ENOMEM;
	for (i = 0; i < ARRAY_SIZE(files); ++i)
		attrs[i] = &files[i].attr;
	for (i = 0; i < ARRAY_SIZE(features); ++i) {
		struct power_feature *f = &features[i];

		f->custom = !read_cap(f, &f->cap);
		if (!collect_presets(f) && !f->custom)
			continue;
		f->obj = kobject_create_and_add(f->name, power_root);
		if (!f->obj) {
			err = -ENOMEM;
			goto fail;
		}
		err = sysfs_create_group(f->obj, &group);
		if (err) {
			kobject_put(f->obj);
			f->obj = NULL;
			goto fail;
		}
		++count;
	}
	if (count) {
		register_tachometers();
		if (has_full_speed()) {
			err = sysfs_create_file(power_root, &fan_switch.attr);
			if (err)
				goto fail;
			fan_switch_present = true;
		}
		err = sysfs_create_file(power_root, &abi.attr);
		if (err)
			goto fail;
		abi_present = true;
		return 0;
	}
	err = -ENODEV;
fail:
	remove_power_files();
	return err;
}

module_init(extra_init);
module_exit(remove_power_files);
MODULE_DESCRIPTION("Lenovo Legion Gen 8-10 WMI power, thermal and read-only fan telemetry");
MODULE_LICENSE("GPL");
MODULE_VERSION("0.5.0");
