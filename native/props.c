/* Experimental SPA Props serialization helper. Does not modify audio. */
#include <spa/pod/builder.h>
#include <spa/param/props.h>
#include <spa/param/param.h>
#include <stdint.h>
#include <stddef.h>
#include <math.h>
size_t bam_props(void *buffer, uint32_t capacity, int mute_field, float volume, int mute) {
    if (!buffer || capacity < 128 || (!mute_field && (!isfinite(volume) || volume < 0 || volume > 1))) return 0;
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(buffer, capacity);
    struct spa_pod *p;
    if (mute_field) p = spa_pod_builder_add_object(&b, SPA_TYPE_OBJECT_Props, SPA_PARAM_Props, SPA_PROP_mute, SPA_POD_Bool(mute != 0));
    else p = spa_pod_builder_add_object(&b, SPA_TYPE_OBJECT_Props, SPA_PARAM_Props, SPA_PROP_volume, SPA_POD_Float(volume));
    return p ? SPA_POD_SIZE(p) : 0;
}
