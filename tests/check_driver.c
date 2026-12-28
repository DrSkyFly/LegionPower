/* Compile the driver against a small WMI test double. No privileges or ACPI access. */
#include <assert.h>
#include <ctype.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#include <sys/types.h>

typedef uint32_t u32, __le32;
typedef uint8_t u8;
typedef int acpi_status;
struct acpi_buffer { size_t length; void *pointer; };
union acpi_object {
    int type;
    struct { int type; size_t length; u8 *pointer; } buffer;
    struct { int type; uint64_t value; } integer;
};
struct kobject { int id; };
struct attribute { const char *name; };
struct kobj_attribute { struct attribute attr; void *show; void *store; };
struct attribute_group {
    struct attribute **attrs;
    unsigned short (*is_visible)(struct kobject *, struct attribute *, int);
};
static struct kobject *kernel_kobj;
static bool admin = true, plugged = true, correct_bios = true;
static int mode = 255, active = 255, calls, writes, bad_row = -1;
static int fail_id = -1, short_reply, invalid_read;
static u32 values[1024];
#define ACPI_TYPE_INTEGER 1
#define ACPI_TYPE_BUFFER 2
#define ACPI_ALLOCATE_BUFFER 0
#define ACPI_SUCCESS(x) ((x) == 0)
#define ACPI_FAILURE(x) ((x) != 0)
#define U8_MAX UINT8_MAX
#define U32_MAX UINT32_MAX
#define __init
#define MODULE_DESCRIPTION(x)
#define MODULE_VERSION(x)
#define MODULE_LICENSE(x)
#define module_init(x)
#define module_exit(x)
#define kobject_create_and_add(x, y) ((void)(y), calloc(1,sizeof(struct kobject)))
#define kobject_put(x) free(x)
#define sysfs_create_group(x, y) ((void)(y), 0)
#define sysfs_remove_group(x, y) ((void)0)
#define sysfs_create_file(x, y) ((void)(y), fail_switch ? -ENOMEM : 0)
#define sysfs_remove_file(x, y) ((void)0)
#define sysfs_emit sprintf
#define __ATTR(x,m,r,w) {{#x},r,w}
#define kfree free
#define capable(x) admin
#define power_supply_is_system_supplied() plugged
#define KERNEL_VERSION(a,b,c) (((a)<<16) | ((b)<<8) | (c))
static int test_kernel = KERNEL_VERSION(7,0,0);
#define LINUX_VERSION_CODE test_kernel
enum { DMI_SYS_VENDOR, DMI_PRODUCT_NAME, DMI_PRODUCT_VERSION, DMI_BIOS_VERSION, DMI_PRODUCT_FAMILY };
static const char *product = "", *family = "";
static bool generic, other_present = true;
static int cap_count = 70;
static const char *dmi_get_system_info(int key)
{
    if (key == DMI_PRODUCT_VERSION) return product;
    if (key == DMI_PRODUCT_FAMILY) return family;
    return "";
}
#define dmi_match(x,y) (correct_bios && ((x) == DMI_SYS_VENDOR || !generic))
#define wmi_has_guid(x) (strcmp((x), OTHER) || other_present)
#define BIT(n) (1U << (n))
#define DECLARE_BITMAP(b,n) bool b[n]
#define __set_bit(n,b) (b[n] = true)
#define test_bit(n,b) b[n]
#define find_first_bit(b,n) find_next_bit(b,n,0)
#define DEFINE_MUTEX(n) int n
#define mutex_lock(p) assert(++(*(p)) == 1)
#define mutex_unlock(p) assert(--(*(p)) == 0)
#define cpu_to_le32(v) (v)
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
static unsigned find_next_bit(bool *b, unsigned n, unsigned off)
{ while(off < n && !b[off]) ++off; return off; }
static unsigned find_last_bit(bool *b, unsigned n)
{ for (int i = n - 1; i >= 0; --i) if(b[i]) return i; return n; }
static int kstrtou32(const char *s, int base, u32 *out)
{
    char *end;
    unsigned long n = strtoul(s, &end, base);
    if (*end || s == end || n > U32_MAX) return -EINVAL;
    *out = n;
    return 0;
}
static u32 get_unaligned_le32(const void *p) { u32 v; memcpy(&v, p, 4); return v; }
static int wmi_instance_count(const char *);
static int wmi_query_block(const char *, u8, struct acpi_buffer *);
static int wmi_evaluate_method(const char *, int, u32, struct acpi_buffer *,struct acpi_buffer *);
typedef unsigned short umode_t;
enum hwmon_sensor_types { hwmon_fan, hwmon_temp };
enum { hwmon_fan_input, hwmon_fan_label, hwmon_fan_target };
#define HWMON_F_INPUT BIT(hwmon_fan_input)
#define HWMON_F_LABEL BIT(hwmon_fan_label)
#define HWMON_CHANNEL_INFO(t,...) (&(const struct hwmon_channel_info){hwmon_##t,(const u32[]){__VA_ARGS__,0}})
struct device { bool parent; };
struct hwmon_channel_info { enum hwmon_sensor_types type; const u32 *config; };
struct hwmon_ops {
    umode_t (*is_visible)(const void *, enum hwmon_sensor_types, u32, int);
    int (*read)(struct device *, enum hwmon_sensor_types, u32, int, long *);
    int (*read_string)(struct device *, enum hwmon_sensor_types, u32, int, const char **);
    void *write;
};
struct hwmon_chip_info {
    const struct hwmon_ops *ops;
    const struct hwmon_channel_info *const *info;
};
static int live_devices, fail_tach;
static int fail_switch, fan_writes;
static u32 fan_cap[3] = {0x04020000,7,0}, full_speed;
static u32 fan_data[][3] = {{0x04030001,7,1},{0x04030002,7,1}};
static u32 fan_rpm[] = {2700,3400};
#define IS_ERR(p) ((p)==(void*)-1)
static struct device *root_device_register(const char *name)
{
    assert(!live_devices && !strcmp(name, "legion_power_extra"));
    if (fail_tach==1) return (void*)-1;
    struct device *d=calloc(1,sizeof(*d));
    d->parent=true;
    live_devices++;
    return d;
}
static struct device *hwmon_device_register_with_info(struct device *parent, const char *name,
        void *data, const struct hwmon_chip_info *info, void *groups)
{
    assert(live_devices==1 && parent->parent && !strcmp(name, "legion_power"));
    assert(!info->ops->write && info->info[0]->type==hwmon_fan && !info->info[1]);
    for (int i=0; i<2; ++i) assert(info->info[0]->config[i]==(HWMON_F_INPUT | HWMON_F_LABEL));
    assert(info->info[0]->config[2]==HWMON_F_INPUT && info->info[0]->config[3]==HWMON_F_INPUT);
    assert(!info->info[0]->config[4]);
    if (fail_tach==2) return (void*)-1;
    live_devices++;
    return calloc(1,sizeof(struct device));
}
static void hwmon_device_unregister(struct device *d)
{ assert(live_devices==2 && !d->parent); live_devices--; free(d); }
static void root_device_unregister(struct device *d)
{ assert(live_devices==1 && d->parent); live_devices--; free(d); }
#include "driver-body.c"

static u32 caps[128][6] = {
    [0]={0x01010100,1,65,1,60,130}, [1]={0x01010200,1,85,1,60,130},
    [2]={0x01010300,1,125,1,60,130}, [5]={0x01020100,1,55,1,50,105},
    [6]={0x01020200,1,70,1,50,105}, [7]={0x01020300,1,95,1,50,105},
    [10]={0x01030100,1,75,1,70,150}, [11]={0x01030200,1,102,1,70,150},
    [12]={0x01030300,1,145,1,70,150}, [15]={0x01040100,1,100,1,85,100},
    [18]={0x0104ff00,7,100,1,85,100}, [48]={0x0203ff00,7,87,1,75,87},
    [40]={0x02020100,0x401,55,0,55,120}, [41]={0x02020200,0x401,80,1,55,120},
    [42]={0x02020300,0x401,115,1,55,120}, [66]={0x020b0200,0x401,0,0,0,0},
    [28]={0x0106ff00,7,55,1,30,105}, [38]={0x0201ff00,0x407,0,1,0,25},
    [43]={0x0202ff00,0x407,80,1,55,120}, [53]={0x0204ff00,7,55,1,15,80},
    [68]={0x020bff00,0x407,0,1,0,15}
};
static int wmi_instance_count(const char *guid)
{
    if (!strcmp(guid, CAPS00)) return 22;
    if (!strcmp(guid, CAPS)) return cap_count;
    assert(!strcmp(guid, STEPS));
    return 28;
}
static int wmi_query_block(const char *guid, u8 idx, struct acpi_buffer *out)
{
    static u32 pair[2];
    union acpi_object *o = calloc(1,sizeof(*o));
    out->pointer = o;
    o->type = ACPI_TYPE_BUFFER;
    if (!strcmp(guid, CAPS00)) {
        static u32 empty[3];
        assert(idx < 22);
        o->buffer.pointer = (void *)(idx == 12 ? fan_cap :
                (idx == 13 || idx == 14) ? fan_data[idx-13] : empty);
        o->buffer.length = 12;
    } else if (!strcmp(guid, CAPS)) {
        assert(idx < cap_count && idx < ARRAY_SIZE(caps));
        o->buffer.pointer = (void *)caps[idx];
        o->buffer.length = short_reply ? 23 : 24;
    } else {
        assert(!strcmp(guid, STEPS) && idx < 28);
        pair[0] = idx < 6 ? 0x0201ff00 : idx < 10 ? 0x020bff00 : idx < 24 ? 0x0202ff00 : 0;
        pair[1] = idx < 6 ? idx * 5 : idx < 10 ? (idx - 6)*5 : 55 + (idx - 10)*5;
        if (idx == bad_row) pair[0] = 0;
        o->buffer.pointer = (void *)pair;
        o->buffer.length = 8;
    }
    return 0;
}
static u32 transport[18], reading[18], last_set;

static int wmi_evaluate_method(const char *guid, int instance, u32 id,
                               struct acpi_buffer *in, struct acpi_buffer *out)
{
    assert(instance == 0);
    calls++;
    if ((int)id == fail_id) return 1;
    union acpi_object *o = calloc(1,sizeof(*o));
    out->pointer = o;
    o->type = ACPI_TYPE_INTEGER;
    if (!strcmp(guid, GAMEZONE)) {
        assert((id == 45 || id == 55) && !in->length);
        o->integer.value = id == 45 ? mode : active;
        return 0;
    }
    assert(!strcmp(guid, OTHER));
    u32 *a = in->pointer;
    if (a[0]==0x04020000) {
        assert(!generic);
        assert(power_lock == 1);
        if (id==17) {
            assert(in->length==4);
            o->integer.value = full_speed;
        } else {
            assert(id==18 && in->length==8 && a[1]<=1);
            assert(plugged && admin && mode==255 && active==255);
            full_speed = a[1];
            fan_writes++;
        }
        return 0;
    }
    if (a[0]==0x04030001 || a[0]==0x04030002) {
        assert(id==17 && in->length==(generic?8:4));
        o->integer.value = fan_rpm[a[0]-0x04030001];
        return 0;
    }
    if (generic) {
        assert(in->length == 8 && power_lock == 1);
        for (size_t j=0; j<ARRAY_SIZE(transport); ++j) {
            if (a[0] != transport[j]) continue;
            if (id == 17) {
                assert(!a[1]);
                o->integer.value = reading[j];
            } else {
                assert(id == 18 && mode == 255 && plugged && admin);
                last_set = a[0];
                reading[j] = a[1];
                writes++;
            }
            return 0;
        }
        /* An unsupported mode can return a successful zero. */
        assert(id == 17);
        return 0;
    }
    assert(!(a[0] & 0xffff));
    unsigned i = a[0] >> 16;
    assert(i == 0x106 || i == 0x201 || i == 0x202 || i == 0x204 || i == 0x20b ||
           i == 0x104 || i == 0x203);
    if (id == 17) {
        assert(in->length == 4);
        o->integer.value = invalid_read ? 256 : values[i];
    } else {
        assert(id == 18 && in->length == 8);
        assert(plugged && admin && mode == 255 && active == 255);
        values[i] = a[1];
        writes++;
    }
    return 0;
}
static int store(int index, const char *s)
{ return limit_store(features[index].obj, &files[0], s, strlen(s)); }

static int fan_store(const char *s)
{ return full_speed_store(power_root, &fan_switch, s, strlen(s)); }

static void check_fans(void)
{
    char buf[64];
    assert(fan_switch_present && !strcmp(fan_switch.attr.name,"fan_full_speed"));
    assert(full_speed_show(power_root,&fan_switch,buf)==2 && !strcmp(buf,"0\n"));
    assert(fan_store("")==-EINVAL && fan_store("2")==-EINVAL && fan_store("00")==-EINVAL);
    assert(fan_store("-1")==-EINVAL && fan_store("1x")==-EINVAL && fan_store("1\n2")==-EINVAL);
    assert(fan_store("0")==1 && fan_writes==0);
    admin=false;
    assert(fan_store("1")==-EPERM);
    admin=true;
    plugged=false;
    assert(fan_store("1")==-ENOLINK);
    plugged=true;
    active=2;
    assert(fan_store("1")==-EBUSY);
    active=255; mode=1;
    assert(fan_store("1")==-EBUSY);
    mode=255;
    for (int i=0; i<3; ++i) {
        fan_cap[i]^=1;
        assert(fan_store("1")==-ENODEV);
        fan_cap[i]^=1;
    }
    full_speed=2;
    assert(fan_store("1")==-ENODATA && full_speed_show(power_root,&fan_switch,buf)==-ENODATA);
    full_speed=0;
    for (int i=0; i<4; ++i) {
        fail_id=(int[]){17,18,45,55}[i];
        assert(fan_store("1")==-EIO);
    }
    fail_id=-1;
    assert(!fan_writes && !writes && !power_lock);
    assert(fan_store("1\n")==2 && fan_writes==1 && full_speed==1);
    assert(full_speed_show(power_root,&fan_switch,buf)==2 && !strcmp(buf,"1\n"));
    assert(fan_store("1")==1 && fan_writes==1);
    assert(fan_store("0\n")==2 && fan_writes==2 && !full_speed);
    assert(!writes && !power_lock);
}

static void check_preset(int index, int profile, const char *expected)
{
    char buf[64];
    int was = calls;
    struct kobj_attribute *file = &files[FIRST_PRESET + profile];
    assert(!file->store);
    ssize_t rc = preset_show(features[index].obj, file, buf);
    assert(expected ? rc > 0 && !strcmp(buf, expected) : rc == -ENODATA);
    assert(calls == was);
}

/* IDs are independent of the driver's allowlist. Exercise the four possible
 * CAP01 / current_value mode combinations on all six simulated machines. */
static const struct { const char *name; u32 id; } spec[] = {
    {"ppt_cpu_cl",0x01060000}, {"gpu_nv_ppab",0x02010000},
    {"gpu_nv_ctgp",0x02020000}, {"gpu_nv_ac_offset",0x02040000},
    {"gpu_nv_cpu_boost",0x020b0000}, {"cpu_temp",0x01040000},
    {"gpu_temp",0x02030000}, {"ppt_pl1_spl",0x01020000},
    {"ppt_pl2_sppt",0x01010000}, {"ppt_pl3_fppt",0x01030000},
    {"ppt_pl4_ipl",0x01090000}, {"ppt_pl1_apu_spl",0x01050000},
    {"ppt_pl1_tau",0x01070000}, {"ppt_pl1_spl_cl",0x01020001},
    {"ppt_pl2_sppt_cl",0x01010001}, {"ppt_pl3_fppt_cl",0x01030001},
    {"ppt_pl4_ipl_cl",0x01090001}, {"gpu_nv_bpl",0x020a0000},
};

static void seed_table(unsigned variant)
{
    memset(caps, 0, sizeof(caps));
    for (size_t j=0; j<ARRAY_SIZE(spec); ++j) {
        const u32 id = spec[j].id;
        unsigned scenario = (variant + j) % 4;
        u32 row[6] = {id | (scenario & 1 ? 0xff00 : 0), 7, 80, 5, 65, 95};
        u32 preset[6] = {id | 0x0200, 1, 75, 0, 65, 95};
        transport[j] = id | (scenario & 2 ? 0xff00 : 0);
        reading[j] = 80;
        /* Mode rows may precede, follow or be interspersed with unrelated IDs. */
        memcpy(caps[(j*19+variant)%37], row, sizeof(row));
        memcpy(caps[40+(17-j)], preset, sizeof(preset));
    }
    caps[72][0] = 0x0206ff00; /* boost clock, not a power limit */
    caps[73][0] = 0x0102ff02; /* unknown type */
    caps[74][0] = 0x0202e000; /* Extreme */
    cap_count = 75;
}

static void check_universal(void)
{
    char buf[64];
    const char *models[] = {
        "Legion R9000P ARX8", "Legion Pro 5 16IRX8", "Legion Slim 5 16AHP9",
        "Legion Pro 5 16IRX9", "Legion Pro 7 16AFR10H", "Legion 9 18IAX10"
    };
    const char *reject[] = {NULL, "", "Legion", "LOQ 16IRX9", "Legion Go 16IRX9",
                            "Yoga 16IRX8", "Legion 16IRX11", "Legion Gen7", "Legion 16ARX80",
                            "Legion 16IRX810", "Legion 7 16ACH6H", "notlegion 16IRX9"};
    assert(ARRAY_SIZE(features) == ARRAY_SIZE(spec));
    assert(legion_product("LEGION Gen 10") && legion_product("legion Gen9"));
    for (size_t i=0; i<ARRAY_SIZE(reject); ++i) assert(!legion_product(reject[i]));
    generic = true;
    fan_data[0][1] = 3;
    fan_data[1][0] = 0x04030002;
    fan_rpm[1] = 3021;
    fail_id = -1;
    active = 2; /* 55 is not a portable GameZone method */
    mode = 255;
    assert(extra_init()==-ENODEV);
    product=models[0]; other_present=false;
    assert(extra_init()==-ENODEV);
    other_present=true; correct_bios=false;
    assert(extra_init()==-ENODEV);
    correct_bios=true;
    cap_count=256;
    assert(extra_init()==-ENODEV);
    for (size_t variant=0; variant<ARRAY_SIZE(models); ++variant) {
        product=models[variant];
        seed_table(variant);
        int before=writes;
        assert(!extra_init() && !fan_switch_present && !lpcn62 && abi_present);
        assert(abi_show(power_root, &abi, buf)==2 && !strcmp(buf,"1\n"));
        assert(writes==before && tach_hwmon);
        assert(fan_store("1")==-ENODEV);
        assert(!tach_visible(NULL,hwmon_fan,hwmon_fan_label,1));
        long rpm;
        assert(!tach_read(NULL,hwmon_fan,hwmon_fan_input,1,&rpm) && rpm==3021);
        for (size_t j=0; j<ARRAY_SIZE(spec); ++j) {
            struct power_feature *f=&features[j];
            assert(!strcmp(spec[j].name,f->name) && f->obj && f->custom);
            assert(power_visible(f->obj,NULL,0)==0644);
            assert(power_visible(f->obj,NULL,6)==0 && power_visible(f->obj,NULL,7)==0444);
            check_preset(j,1,"75\n");
            assert(limit_show(f->obj,&files[0],buf)>0 && !strcmp(buf,"80\n"));
            assert(f->value_id==transport[j]);
            assert(limit_show(f->obj,&files[WRITE_READY],buf)>0 && !strcmp(buf,"1\n"));
            assert(store(j,"82")==-ERANGE);
            assert(store(j,"85")==2 && reading[j]==85 && last_set==transport[j]);
            assert(store(j,"80")==2 && reading[j]==80);
        }
        assert(writes==before+36);
        remove_power_files();
        assert(!abi_present && !live_devices && !power_lock);
    }

    /* A duplicate, broken or GET-only descriptor must not unlock writes
     * via a mode-zero fallback. No guessing a transport for two zeroes. */
    seed_table(1);
    memcpy(caps[60],caps[1],sizeof(caps[60]));
    caps[61][0]=spec[2].id; caps[61][1]=7;
    caps[61][2]=80; caps[61][3]=5; caps[61][4]=65; caps[61][5]=95;
    caps[(2*19+1)%37][1]=3;
    caps[(1*19+1)%37][4]=0; reading[1]=0;
    caps[(3*19+1)%37][3]=0;
    caps[(4*19+1)%37][5]=2000;
    caps[(5*19+1)%37][5]=126;
    caps[(6*19+1)%37][1]=1;
    caps[(7*19+1)%37][2]=22;
    caps[(8*19+1)%37][0]=0x0206ff00;
    product=""; family="Legion 7 16IAX10";
    int before=writes;
    assert(!extra_init());
    assert(!features[0].custom);
    for (int j=3;j<=8;j++) assert(!features[j].custom);
    assert(power_visible(features[2].obj,NULL,0)==0444 && store(2,"85")==-EPERM);
    assert(limit_show(features[1].obj,&files[0],buf)>0 && !strcmp(buf,"0\n"));
    assert(limit_show(features[1].obj,&files[WRITE_READY],buf)>0 && !strcmp(buf,"0\n"));
    assert(store(1,"5")==-EOPNOTSUPP);
    mode=2;
    assert(store(9,"85")==-EBUSY);
    mode=255;
    plugged=false;
    assert(store(9,"85")==-ENOLINK);
    plugged=true;
    caps[(9*19+1)%37][0] ^= 1;
    assert(store(9,"85")==-EINVAL);
    assert(writes==before && !power_lock);
    remove_power_files();
    assert(!live_devices);
    puts("Gen 8/9/10 AMD + Intel: 18 ID mappings, both mode bytes, reordered and malformed rows OK");
}

int main(void)
{
    char buf[64];
    long rpm;
    const char *name;
    correct_bios = false;
    assert(extra_init() == -ENODEV);
    correct_bios = true;
    short_reply = 1;
    assert(extra_init() == -ENODEV);
    short_reply = 0;
    fail_switch = 1;
    assert(extra_init() == -ENOMEM && !live_devices && !fan_switch_present);
    fail_switch = 0;
    assert(!extra_init() && !calls && !writes);
    assert(live_devices==2 && tach_hwmon);
    check_fans();
    mode=active=2;
    plugged=admin=false;
    for (int i=0; i<2; ++i) {
        assert(tach_visible(NULL,hwmon_fan,hwmon_fan_input,i)==0444);
        assert(tach_visible(NULL,hwmon_fan,hwmon_fan_label,i)==0444);
        assert(!tach_visible(NULL,hwmon_fan,hwmon_fan_target,i));
        assert(!tach_label(NULL,hwmon_fan,hwmon_fan_label,i,&name));
        assert(!strcmp(name,i?"GPU":"CPU"));
        assert(!tach_read(NULL,hwmon_fan,hwmon_fan_input,i,&rpm) && rpm==fan_rpm[i]);
    }
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,2,&rpm)==-EOPNOTSUPP);
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,-1,&rpm)==-EOPNOTSUPP);
    assert(tach_read(NULL,hwmon_temp,hwmon_fan_input,0,&rpm)==-EOPNOTSUPP);
    fan_rpm[1]=0;
    assert(!tach_read(NULL,hwmon_fan,hwmon_fan_input,1,&rpm) && rpm==0);
    fan_rpm[1]=25500;
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,1,&rpm)==-ENODATA);
    fan_rpm[1]=3021;
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,1,&rpm)==-ENODATA);
    fail_id=17;
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,0,&rpm)==-EIO);
    fail_id=-1;
    assert(!writes && !power_lock);
    mode=active=255;
    plugged=admin=true;
    for (size_t i = 0; i < ARRAY_SIZE(features); ++i) {
        struct power_feature *f = &features[i];
        if (i >= 10) {
            assert(!f->obj);
            continue;
        }
        assert(f->obj);
        if (!f->custom) {
            assert(!f->custom && store(i, "60") == -EPERM);
            assert(limit_show(f->obj, &files[0], buf) == -ENODEV);
            continue;
        }
        values[f->id >> 16] = f->cap.def;
        for (size_t j = 0; j < 6; j++)
            assert(limit_show(f->obj, &files[j], buf) > 0);
    }
    check_preset(2, 0, "55\n");
    check_preset(2, 1, "80\n");
    check_preset(2, 2, "115\n");
    check_preset(4, 1, "0\n");
    check_preset(5, 0, "100\n");
    check_preset(5, 1, NULL);
    check_preset(7, 0, "55\n");
    check_preset(8, 1, "85\n");
    check_preset(9, 2, "145\n");
    assert(store(5, "84") == -ERANGE && store(5, "101") == -ERANGE);
    assert(store(6, "74") == -ERANGE && store(6, "88") == -ERANGE);
    caps[18][1] = 0;
    assert(store(5, "95") == -EINVAL);
    caps[18][1] = 7;
    caps[48][5] = 89;
    assert(store(6, "80") == -EINVAL);
    caps[48][5] = 87;
    values[0x104] = 0;
    assert(store(5, "95") == -ERANGE);
    values[0x104] = 100;
    assert(features[0].cap.step == 1 && features[2].cap.step == 5);
    assert(store(0, "29") == -ERANGE);
    assert(store(1, "2") == -ERANGE);
    assert(store(2, "121") == -ERANGE);
    assert(store(2, "80xyz") == -ERANGE);
    assert(store(3, "-1") == -ERANGE);
    assert(store(4, "20") == -ERANGE);
    assert(store(1, "0") == 1 && writes == 0);
    admin = false;
    assert(store(1, "5") == -EPERM);
    admin = true;
    plugged = false;
    assert(store(1, "5") == -ENOLINK);
    plugged = true;
    mode = 2;
    assert(store(1, "5") == -EBUSY);
    assert(store(5, "95") == -EBUSY && store(6, "80") == -EBUSY);
    mode = 255;
    active = 2;
    assert(store(1, "5") == -EBUSY);
    active = 255;
    fail_id = 55;
    assert(store(2, "90") == -EIO);
    fail_id = 18;
    assert(store(2, "90") == -EIO);
    fail_id = -1;
    invalid_read = 1;
    assert(store(2, "90") == -ERANGE);
    invalid_read = 0;
    bad_row = 16;
    assert(store(2, "90") == -EINVAL);
    bad_row = -1;
    caps[43][5] -= 5;
    assert(store(2, "90") == -ESTALE);
    caps[43][5] += 5;
    caps[43][1] &= ~4;
    assert(store(2, "90") == -EINVAL);
    caps[43][1] |= 4;
    assert(!writes);
    assert(store(0, "31") == 2 && values[0x106] == 31);
    assert(store(1, "5") == 1 && values[0x201] == 5);
    assert(store(1, "0") == 1 && values[0x201] == 0);
    assert(store(2, "65") == 2 && values[0x202] == 65);
    assert(store(3, "60") == 2 && values[0x204] == 60);
    assert(store(4, "15") == 2 && values[0x20b] == 15);
    assert(store(5, "95") == 2 && values[0x104] == 95);
    assert(store(6, "80") == 2 && values[0x203] == 80);
    assert(writes == 8 && power_lock == 0);
    remove_power_files();
    assert(!fan_switch_present && fan_writes==2);
    fan_cap[1]=3;
    assert(!extra_init() && !fan_switch_present && tach_hwmon);
    remove_power_files();
    fan_cap[1]=7;
    caps[18][1] = 0; /* HTCS disables CPU temperature writes. */
    caps[41][0] = 0x02020300; /* table row in an unexpected position */
    caps[42][2] = 250; /* outside bounds */
    assert(!extra_init());
    check_preset(5, 0, "100\n");
    check_preset(2, 1, NULL);
    check_preset(2, 2, NULL);
    assert(!features[5].custom && store(5, "96") == -EPERM);
    assert(writes == 8);
    remove_power_files();
    assert(!live_devices);
    for (fail_tach=1; fail_tach<=2; fail_tach++) {
        assert(!extra_init() && !tach_hwmon && !live_devices && features[2].custom);
        remove_power_files();
    }
    fail_tach=0;
    fan_data[0][1]=1;
    assert(!extra_init() && !tach_present[0] && tach_present[1]);
    assert(tach_read(NULL,hwmon_fan,hwmon_fan_input,0,&rpm)==-EOPNOTSUPP);
    remove_power_files();
    fan_data[1][0]=0x04030001;
    assert(!extra_init() && !tach_hwmon && !live_devices);
    remove_power_files();
    assert(writes == 8);
    check_universal();
    puts("WMI driver simulation OK");
    return 0;
}
