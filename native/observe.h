/* Read-only SPA Props decoder; does not depend on a PipeWire connection. */
#ifndef BAM_NATIVE_OBSERVE_H
#define BAM_NATIVE_OBSERVE_H
#include <stdbool.h>
#include <stdint.h>
#include <math.h>
#include <spa/pod/iter.h>
#include <spa/param/props.h>
#include <spa/param/param.h>

#define BAM_OBS_VOLUME 1u
#define BAM_OBS_MUTE 2u

struct bam_observation {
    uint32_t flags;
    float volume;
    int mute;
};
static inline void bam_decode_props(
    const struct spa_pod *param, struct bam_observation *out)
{
    if (!param || !out || !spa_pod_is_object(param))
        return;
    const struct spa_pod_object *object = (const struct spa_pod_object *)param;
    if (object->body.type != SPA_TYPE_OBJECT_Props)
        return;
    const struct spa_pod_prop *prop;
    SPA_POD_OBJECT_FOREACH(object, prop) {
        if (prop->key == SPA_PROP_volume) {
            float value;
            if (spa_pod_get_float(&prop->value, &value) == 0 &&
                isfinite(value) && value >= 0.0f) {
                out->volume = value;
                out->flags |= BAM_OBS_VOLUME;
            }
        } else if (prop->key == SPA_PROP_mute) {
            bool value;
            if (spa_pod_get_bool(&prop->value, &value) == 0) {
                out->mute = value ? 1 : 0;
                out->flags |= BAM_OBS_MUTE;
            }
        }
    }
}
#endif
