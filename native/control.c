/*
 * Experimental native PipeWire stream control.
 * This uses node SPA Props, and intentionally restricts writes to application
 * streams, never hardware devices or BAM virtual outputs. A successful
 * pw_core_sync does not prove that the audio manager accepted the value;
 * property confirmation will be implemented in a subsequent milestone.
 */
#include <pipewire/pipewire.h>
#include <spa/pod/builder.h>
#include <spa/param/props.h>
#include <spa/param/param.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

struct bam_control {
    struct pw_main_loop *loop;
    struct pw_context *context;
    struct pw_core *core;
    struct pw_registry *registry;
    struct pw_node *node;
    struct spa_hook registry_listener;
    struct spa_hook core_listener;
    uint32_t target;
    int is_mute;
    float value;
    int scan_sync;
    int write_sync;
    int found;
    int result;
};

static void bam_done(void *data, uint32_t id, int seq) {
    struct bam_control *s = data;
    (void)id;
    if (seq == s->write_sync && s->write_sync > 0) {
        s->result = 0; /* accepted into core event stream, not verified */
        pw_main_loop_quit(s->loop);
    } else if (seq == s->scan_sync && !s->found) {
        s->result = 4; /* node not found / not a stream */
        pw_main_loop_quit(s->loop);
    }
}

static void bam_error(void *data, uint32_t id, int seq, int res, const char *message) {
    struct bam_control *s = data;
    (void)id; (void)seq; (void)res; (void)message;
    s->result = 5;
    pw_main_loop_quit(s->loop);
}

static const struct pw_core_events bam_core_events = {
    PW_VERSION_CORE_EVENTS,
    .done = bam_done,
    .error = bam_error,
};

static void bam_global(void *data, uint32_t id, uint32_t permissions,
                       const char *type, uint32_t version,
                       const struct spa_dict *props) {
    struct bam_control *s = data;
    (void)permissions; (void)version;
    if (s->found || id != s->target ||
        strcmp(type, PW_TYPE_INTERFACE_Node) != 0 || props == NULL) return;

    const char *klass = spa_dict_lookup(props, PW_KEY_MEDIA_CLASS);
    if (!klass || (strcmp(klass, "Stream/Output/Audio") != 0 &&
                   strcmp(klass, "Stream/Input/Audio") != 0)) return;

    s->found = 1;
    s->node = pw_registry_bind(s->registry, id, PW_TYPE_INTERFACE_Node,
                                PW_VERSION_NODE, 0);
    if (!s->node) {
        s->result = 6;
        pw_main_loop_quit(s->loop);
        return;
    }
    union { uint64_t alignment; uint8_t bytes[256]; } storage = {0};
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(storage.bytes, sizeof(storage.bytes));
    struct spa_pod *pod = s->is_mute
        ? spa_pod_builder_add_object(&builder, SPA_TYPE_OBJECT_Props,
                                     SPA_PARAM_Props,
                                     SPA_PROP_mute, SPA_POD_Bool(s->value != 0.f))
        : spa_pod_builder_add_object(&builder, SPA_TYPE_OBJECT_Props,
                                     SPA_PARAM_Props,
                                     SPA_PROP_volume, SPA_POD_Float(s->value));
    if (!pod || pw_node_set_param(s->node, SPA_PARAM_Props, 0, pod) < 0) {
        s->result = 7;
        pw_main_loop_quit(s->loop);
        return;
    }
    s->write_sync = pw_core_sync(s->core, PW_ID_CORE, 0);
    if (s->write_sync < 0) {
        s->result = 8;
        pw_main_loop_quit(s->loop);
    }
}

static const struct pw_registry_events bam_registry_events = {
    PW_VERSION_REGISTRY_EVENTS,
    .global = bam_global,
};

int bam_pw_set_stream_prop(uint32_t node, int is_mute, float value) {
    if ((!is_mute && (!isfinite(value) || value < 0.f || value > 1.f)) ||
        (is_mute && value != 0.f && value != 1.f)) return 2;
    struct bam_control s = {0};
    s.target = node;
    s.is_mute = is_mute != 0;
    s.value = value;
    s.result = 9;
    pw_init(NULL, NULL);
    s.loop = pw_main_loop_new(NULL);
    if (!s.loop) { pw_deinit(); return 10; }
    s.context = pw_context_new(pw_main_loop_get_loop(s.loop), NULL, 0);
    if (!s.context) { s.result = 11; goto cleanup; }
    s.core = pw_context_connect(s.context, NULL, 0);
    if (!s.core) { s.result = 12; goto cleanup; }
    pw_core_add_listener(s.core, &s.core_listener, &bam_core_events, &s);
    s.registry = pw_core_get_registry(s.core, PW_VERSION_REGISTRY, 0);
    if (!s.registry) { s.result = 13; goto cleanup; }
    pw_registry_add_listener(s.registry, &s.registry_listener,
                             &bam_registry_events, &s);
    s.scan_sync = pw_core_sync(s.core, PW_ID_CORE, 0);
    if (s.scan_sync < 0) { s.result = 14; goto cleanup; }
    pw_main_loop_run(s.loop);
cleanup:
    if (s.node) pw_proxy_destroy((struct pw_proxy *)s.node);
    if (s.registry) pw_proxy_destroy((struct pw_proxy *)s.registry);
    if (s.core) pw_core_disconnect(s.core);
    if (s.context) pw_context_destroy(s.context);
    pw_main_loop_destroy(s.loop);
    pw_deinit();
    return s.result;
}
