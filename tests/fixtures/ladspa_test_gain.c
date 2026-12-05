/* Minimal self-contained LADSPA ABI test fixture (no system ladspa.h needed).
 * Real native DSP: out[n] = in[n] * gain. Build only during CI tests.
 */
#include <stdlib.h>
#include <stddef.h>

typedef float Data;
typedef void *Handle;
typedef struct Descriptor Descriptor;
struct Descriptor {
    unsigned long UniqueID;
    const char *Label;
    int Properties;
    const char *Name;
    const char *Maker;
    const char *Copyright;
    unsigned long PortCount;
    const int *PortDescriptors;
    const char **PortNames;
    const void *PortRangeHints;
    void *ImplementationData;
    Handle (*instantiate)(const Descriptor *, unsigned long);
    void (*connect_port)(Handle, unsigned long, Data *);
    void (*activate)(Handle);
    void (*run)(Handle, unsigned long);
    void (*run_adding)(Handle, unsigned long);
    void (*set_run_adding_gain)(Handle, Data);
    void (*deactivate)(Handle);
    void (*cleanup)(Handle);
};
struct Effect { Data *in, *out, *gain; };
static Handle instantiate(const Descriptor *desc, unsigned long rate) {
    (void)desc; (void)rate;
    return calloc(1, sizeof(struct Effect));
}
static void connect_port(Handle handle, unsigned long port, Data *ptr) {
    struct Effect *fx = (struct Effect *)handle;
    if (port == 0) fx->in = ptr;
    if (port == 1) fx->out = ptr;
    if (port == 2) fx->gain = ptr;
}
static void run(Handle handle, unsigned long samples) {
    struct Effect *fx = (struct Effect *)handle;
    for (unsigned long n = 0; n < samples; n++)
        fx->out[n] = fx->in[n] * (*fx->gain);
}
static void cleanup(Handle handle) { free(handle); }
static const int ports[] = { 1 | 8, 2 | 8, 1 | 4 };
static const char *names[] = {"Input", "Output", "Gain"};
static const Descriptor descriptor = {
    991001, "bam_test_gain", 0,
    "BAM Offline Test Gain", "BAM Test Suite", "MIT",
    3, ports, names, NULL, NULL,
    instantiate, connect_port, NULL, run, NULL, NULL, NULL, cleanup
};
const Descriptor *ladspa_descriptor(unsigned long index) {
    return index == 0 ? &descriptor : NULL;
}
