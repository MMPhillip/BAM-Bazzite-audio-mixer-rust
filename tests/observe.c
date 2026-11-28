#include "../native/observe.h"
#include <assert.h>
#include <stdio.h>
#include <spa/pod/builder.h>

static void props_are_observed(void) {
    union { uint64_t alignment; uint8_t bytes[512]; } buffer = {0};
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(buffer.bytes, sizeof(buffer.bytes));
    struct spa_pod *pod = spa_pod_builder_add_object(
        &b, SPA_TYPE_OBJECT_Props, SPA_PARAM_Props,
        SPA_PROP_volume, SPA_POD_Float(0.43f),
        SPA_PROP_mute, SPA_POD_Bool(true));
    assert(pod != NULL);
    struct bam_observation observation = {0};
    bam_decode_props(pod, &observation);
    assert(observation.flags == (BAM_OBS_VOLUME | BAM_OBS_MUTE));
    assert(observation.volume > 0.429f && observation.volume < 0.431f);
    assert(observation.mute == 1);
}
static void null_and_unrelated_params_are_unknown(void) {
    struct bam_observation observation = {0};
    bam_decode_props(NULL, &observation);
    assert(observation.flags == 0);
    union { uint64_t alignment; uint8_t bytes[256]; } buffer = {0};
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(buffer.bytes, sizeof(buffer.bytes));
    struct spa_pod *pod = spa_pod_builder_add_object(
        &b, SPA_TYPE_OBJECT_Props, SPA_PARAM_Props,
        SPA_PROP_frequency, SPA_POD_Float(100.0f));
    bam_decode_props(pod, &observation);
    assert(observation.flags == 0);
}
static void partial_fields_preserve_unknown(void) {
    union { uint64_t alignment; uint8_t bytes[256]; } buffer = {0};
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(buffer.bytes, sizeof(buffer.bytes));
    struct spa_pod *pod = spa_pod_builder_add_object(
        &b, SPA_TYPE_OBJECT_Props, SPA_PARAM_Props,
        SPA_PROP_mute, SPA_POD_Bool(false));
    struct bam_observation observation = {0};
    bam_decode_props(pod, &observation);
    assert(observation.flags == BAM_OBS_MUTE);
    assert(observation.mute == 0);
}
int main(void) {
    props_are_observed();
    null_and_unrelated_params_are_unknown();
    partial_fields_preserve_unknown();
    puts("SPA Props decoder: 3 tests passed");
    return 0;
}
