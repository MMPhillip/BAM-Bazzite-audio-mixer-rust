/*
 * BAM experimental persistent PipeWire control session.
 * Single-threaded control plane; this is NOT the real-time audio thread.
 * Registry events are applied when the loop is pumped during requests.
 * Only Stream/{Input,Output}/Audio nodes can be changed.
 */
#include <pipewire/pipewire.h>
#include <spa/pod/builder.h>
#include <spa/param/props.h>
#include <spa/param/param.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include "observe.h"

#define BAM_MAX_STREAMS 512
#define BAM_DEFAULT_TIMEOUT_MS 1500
struct bam_entry {
    uint32_t id;
    struct pw_node *proxy;
    struct spa_hook listener;
    struct bam_observation observed;
    int enum_seq;
    int listener_added;
    int alive;
};
struct bam_pw_session {
    struct pw_main_loop *loop;
    struct pw_context *context;
    struct pw_core *core;
    struct pw_registry *registry;
    struct spa_hook core_listener;
    struct spa_hook registry_listener;
    struct bam_entry streams[BAM_MAX_STREAMS];
    int expected_seq;
    int waiting;
    int failed;
    int entered;
    int enum_sequence;
};

static uint64_t monotonic_ms(void) {
    struct timespec ts = {0};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}
static void bam_done(void *data, uint32_t id, int seq) {
    struct bam_pw_session *s = data;
    if (id == PW_ID_CORE && s->waiting && seq == s->expected_seq)
        s->waiting = 0;
}
static void bam_error(void *data, uint32_t id, int seq, int res, const char *message) {
    struct bam_pw_session *s = data;
    (void)id; (void)seq; (void)res; (void)message;
    s->failed = 1;
    s->waiting = 0;
}
static const struct pw_core_events core_events = {
    PW_VERSION_CORE_EVENTS, .done = bam_done, .error = bam_error,
};

/* The parameter callback only accepts replies to the current enumeration.
 * Older broadcasts can never masquerade as a readback of the new request. */
static void bam_node_param(void *data, int seq, uint32_t id, uint32_t index,
                           uint32_t next, const struct spa_pod *param) {
    struct bam_entry *entry = data;
    (void)index; (void)next;
    if (entry->alive && id == SPA_PARAM_Props &&
        seq == entry->enum_seq)
        bam_decode_props(param, &entry->observed);
}
static const struct pw_node_events node_events = {
    PW_VERSION_NODE_EVENTS, .param = bam_node_param,
};
static void bam_release_proxy(struct bam_entry *entry) {
    if (entry->listener_added) {
        spa_hook_remove(&entry->listener);
        entry->listener_added = 0;
    }
    if (entry->proxy) {
        pw_proxy_destroy((struct pw_proxy *)entry->proxy);
        entry->proxy = NULL;
    }
    entry->enum_seq = 0;
    entry->observed = (struct bam_observation){0};
}
static int bam_ensure_proxy(struct bam_pw_session *s, struct bam_entry *entry) {
    if (!entry->proxy) {
        entry->proxy = pw_registry_bind(s->registry, entry->id,
                                        PW_TYPE_INTERFACE_Node,
                                        PW_VERSION_NODE, 0);
        if (!entry->proxy) return 6;
    }
    if (!entry->listener_added) {
        if (pw_node_add_listener(entry->proxy, &entry->listener,
                                 &node_events, entry) < 0)
            return 7;
        entry->listener_added = 1;
    }
    return 0;
}

static void bam_global(void *data, uint32_t id, uint32_t permissions,
                       const char *type, uint32_t version,
                       const struct spa_dict *props) {
    struct bam_pw_session *s = data;
    (void)permissions; (void)version;
    if (!props || strcmp(type, PW_TYPE_INTERFACE_Node) != 0) return;
    const char *klass = spa_dict_lookup(props, PW_KEY_MEDIA_CLASS);
    if (!klass || (strcmp(klass, "Stream/Output/Audio") != 0 &&
                   strcmp(klass, "Stream/Input/Audio") != 0)) return;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (s->streams[i].alive && s->streams[i].id == id) return;
        /* The server may reuse a registry id before the next explicit pump. */
        if (!s->streams[i].alive && s->streams[i].id == id &&
            s->streams[i].proxy) {
            bam_release_proxy(&s->streams[i]);
        }
    }
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (!s->streams[i].alive && !s->streams[i].proxy) {
            s->streams[i].id = id;
            s->streams[i].alive = 1;
            return;
        }
    }
}
static void bam_remove(void *data, uint32_t id) {
    struct bam_pw_session *s = data;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++)
        if (s->streams[i].alive && s->streams[i].id == id)
            s->streams[i].alive = 0;
}
static const struct pw_registry_events registry_events = {
    PW_VERSION_REGISTRY_EVENTS, .global = bam_global, .global_remove = bam_remove,
};
static void reap(struct bam_pw_session *s) {
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++)
        if (!s->streams[i].alive && s->streams[i].proxy) {
            bam_release_proxy(&s->streams[i]);
        }
}
static int wait_sync(struct bam_pw_session *s, unsigned timeout_ms) {
    if (!s || s->failed) return 5;
    s->waiting = 1;
    s->expected_seq = pw_core_sync(s->core, PW_ID_CORE, 0);
    if (s->expected_seq < 0) { s->waiting = 0; return 8; }
    uint64_t deadline = monotonic_ms() + (timeout_ms ? timeout_ms : BAM_DEFAULT_TIMEOUT_MS);
    while (s->waiting && !s->failed) {
        uint64_t now = monotonic_ms();
        if (now >= deadline) { s->waiting = 0; return 9; }
        int remaining = (int)(deadline - now);
        if (remaining > 100) remaining = 100;
        if (pw_loop_iterate(pw_main_loop_get_loop(s->loop), remaining) < 0) {
            s->waiting = 0;
            return 10;
        }
    }
    return s->failed ? 5 : 0;
}
void bam_pw_session_close(struct bam_pw_session *s) {
    if (!s) return;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++)
        bam_release_proxy(&s->streams[i]);
    if (s->registry) {
        spa_hook_remove(&s->registry_listener);
        pw_proxy_destroy((struct pw_proxy *)s->registry);
    }
    if (s->core) {
        spa_hook_remove(&s->core_listener);
        pw_core_disconnect(s->core);
    }
    if (s->context) pw_context_destroy(s->context);
    if (s->loop) {
        if (s->entered) pw_loop_leave(pw_main_loop_get_loop(s->loop));
        pw_main_loop_destroy(s->loop);
    }
    free(s);
    pw_deinit();
}
struct bam_pw_session *bam_pw_session_open(unsigned timeout_ms) {
    pw_init(NULL, NULL);
    struct bam_pw_session *s = calloc(1, sizeof(*s));
    if (!s) { pw_deinit(); return NULL; }
    s->loop = pw_main_loop_new(NULL);
    if (!s->loop) goto failed;
    pw_loop_enter(pw_main_loop_get_loop(s->loop));
    s->entered = 1;
    s->context = pw_context_new(pw_main_loop_get_loop(s->loop), NULL, 0);
    if (!s->context) goto failed;
    s->core = pw_context_connect(s->context, NULL, 0);
    if (!s->core) goto failed;
    pw_core_add_listener(s->core, &s->core_listener, &core_events, s);
    s->registry = pw_core_get_registry(s->core, PW_VERSION_REGISTRY, 0);
    if (!s->registry) goto failed;
    pw_registry_add_listener(s->registry, &s->registry_listener, &registry_events, s);
    if (wait_sync(s, timeout_ms) == 0) return s;
failed:
    bam_pw_session_close(s);
    return NULL;
}
static int pump(struct bam_pw_session *s) {
    if (!s || s->failed) return 5;
    /* Pull pending add/remove notifications without waiting for I/O. */
    for (int i = 0; i < 16; i++) {
        int result = pw_loop_iterate(pw_main_loop_get_loop(s->loop), 0);
        if (result < 0) {
            s->failed = 1;
            return 10;
        }
        if (result == 0) break;
    }
    reap(s);
    return s->failed ? 5 : 0;
}

int bam_pw_session_poll(struct bam_pw_session *s) {
    return pump(s);
}

int bam_pw_session_snapshot(struct bam_pw_session *s, uint32_t *ids,
                            size_t limit, size_t *count) {
    if (!s || !count || (limit && !ids)) return 1;
    int status = pump(s);
    if (status) return status;
    size_t total = 0;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (!s->streams[i].alive) continue;
        if (total < limit) ids[total] = s->streams[i].id;
        total++;
    }
    *count = total;
    return 0;
}

int bam_pw_session_ping(struct bam_pw_session *s, unsigned timeout_ms) {
    int status = pump(s);
    if (status) return status;
    status = wait_sync(s, timeout_ms);
    if (status == 9 || status == 10 || status == 8) s->failed = 1;
    return status;
}
size_t bam_pw_session_list(struct bam_pw_session *s, uint32_t *ids, size_t limit) {
    if (!s) return 0;
    if (pump(s) != 0) return 0;
    size_t total = 0;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (!s->streams[i].alive) continue;
        if (ids && total < limit) ids[total] = s->streams[i].id;
        total++;
    }
    return total;
}
int bam_pw_session_set(struct bam_pw_session *s, uint32_t node,
                       int is_mute, float value, unsigned timeout_ms) {
    if (!s) return 1;
    if ((!is_mute && (!isfinite(value) || value < 0.f || value > 1.f)) ||
        (is_mute && value != 0.f && value != 1.f)) return 2;
    if (s->failed) return 5;
    int pump_status = pump(s);
    if (pump_status) return pump_status;
    struct bam_entry *entry = NULL;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (s->streams[i].alive && s->streams[i].id == node) {
            entry = &s->streams[i]; break;
        }
    }
    if (!entry) return 4;
    int proxy_status = bam_ensure_proxy(s, entry);
    if (proxy_status) return proxy_status;
    union { uint64_t align; uint8_t bytes[256]; } storage = {0};
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(storage.bytes, sizeof(storage.bytes));
    struct spa_pod *pod = is_mute
        ? spa_pod_builder_add_object(&b, SPA_TYPE_OBJECT_Props,
                 SPA_PARAM_Props, SPA_PROP_mute, SPA_POD_Bool(value != 0.f))
        : spa_pod_builder_add_object(&b, SPA_TYPE_OBJECT_Props,
                 SPA_PARAM_Props, SPA_PROP_volume, SPA_POD_Float(value));
    if (!pod || pw_node_set_param(entry->proxy, SPA_PARAM_Props, 0, pod) < 0)
        return 7;
    /* Sync signals protocol ordering; it is NOT an observed volume acknowledgement. */
    int status = wait_sync(s, timeout_ms);
    if (status == 9 || status == 10 || status == 8) s->failed = 1;
    return status;
}


/* Readback is queried independently of set_param and never assumes that
 * submitting a request means that WirePlumber applied it. Status 15 means
 * that a readable SPA Props volume/mute field was not exposed by this node. */
int bam_pw_session_read(struct bam_pw_session *s, uint32_t node,
                        uint32_t *flags, float *volume, int *mute,
                        unsigned timeout_ms) {
    if (!s || !flags || !volume || !mute) return 1;
    *flags = 0; *volume = 0.f; *mute = 0;
    int status = pump(s);
    if (status) return status;
    struct bam_entry *entry = NULL;
    for (unsigned i = 0; i < BAM_MAX_STREAMS; i++) {
        if (s->streams[i].alive && s->streams[i].id == node) {
            entry = &s->streams[i];
            break;
        }
    }
    if (!entry) return 4;
    status = bam_ensure_proxy(s, entry);
    if (status) return status;
    entry->observed = (struct bam_observation){0};
    if (s->enum_sequence == INT32_MAX) s->enum_sequence = 0;
    entry->enum_seq = ++s->enum_sequence;
    if (pw_node_enum_params(entry->proxy, entry->enum_seq,
                            SPA_PARAM_Props, 0, 1, NULL) < 0)
        return 16;
    status = wait_sync(s, timeout_ms);
    if (status == 9 || status == 10 || status == 8) s->failed = 1;
    if (status) return status;
    if (!entry->alive) return 4;
    if (!entry->observed.flags) return 15;
    *flags = entry->observed.flags;
    *volume = entry->observed.volume;
    *mute = entry->observed.mute;
    return 0;
}
