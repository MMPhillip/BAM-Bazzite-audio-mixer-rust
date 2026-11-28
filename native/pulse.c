/* BAM native, bounded libpulse client for pipewire-pulse sink inputs.
 * Single owner, no subprocesses, and never touches hardware sink volume.
 * Every write is independently re-read; failed confirmation is not success.
 */
#define _DEFAULT_SOURCE
#include <pulse/pulseaudio.h>
#include <math.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#define BAM_PA_MAX 256
#define BAM_PA_TIMEOUT_MS 1000
struct bam_pa_info {
    uint32_t index;
    uint32_t channels;
    float gain;
    int mute;
};
struct bam_pa_session {
    pa_mainloop *loop;
    pa_context *context;
};
struct bam_pa_query {
    struct bam_pa_info *items;
    size_t cap;
    size_t count;
    int finished;
    int error;
};
struct bam_pa_success { int finished; int success; };

static uint64_t now_ms(void) {
    struct timespec t = {0};
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
static int bam_pa_poll(struct bam_pa_session *s) {
    int retval = 0;
    if (!s || !s->loop || !s->context) return 1;
    if (pa_mainloop_iterate(s->loop, 0, &retval) < 0) return 5;
    if (pa_context_get_state(s->context) != PA_CONTEXT_READY) return 5;
    return 0;
}
static int bam_pa_wait(struct bam_pa_session *s, pa_operation *op,
                       int *done, unsigned timeout) {
    if (!op) return 7;
    uint64_t limit = now_ms() + (timeout ? timeout : BAM_PA_TIMEOUT_MS);
    int status = 0;
    while (!*done) {
        status = bam_pa_poll(s);
        if (status) break;
        if (now_ms() >= limit) { status = 9; break; }
        usleep(2000);
    }
    if (status != 0) pa_operation_cancel(op);
    pa_operation_unref(op);
    return status;
}
static void bam_pa_info_cb(pa_context *c, const pa_sink_input_info *info,
                           int eol, void *userdata) {
    struct bam_pa_query *q = userdata;
    (void)c;
    if (eol) { q->finished = 1; if (eol < 0) q->error = 1; return; }
    if (!info) { q->error = 1; q->finished = 1; return; }
    if (q->count < q->cap) {
        struct bam_pa_info *r = &q->items[q->count];
        r->index = info->index;
        r->channels = info->volume.channels;
        r->gain = (float)pa_sw_volume_to_linear(pa_cvolume_avg(&info->volume));
        r->mute = info->mute ? 1 : 0;
    }
    q->count++;
}
static void bam_pa_success_cb(pa_context *c, int success, void *userdata) {
    struct bam_pa_success *s = userdata;
    (void)c;
    s->success = success != 0;
    s->finished = 1;
}
void bam_pa_close(struct bam_pa_session *s) {
    if (!s) return;
    if (s->context) {
        pa_context_disconnect(s->context);
        pa_context_unref(s->context);
    }
    if (s->loop) pa_mainloop_free(s->loop);
    free(s);
}
struct bam_pa_session *bam_pa_open(unsigned timeout_ms) {
    struct bam_pa_session *s = calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->loop = pa_mainloop_new();
    if (!s->loop) goto fail;
    s->context = pa_context_new(pa_mainloop_get_api(s->loop), "BAM native stream controller");
    if (!s->context) goto fail;
    if (pa_context_connect(s->context, NULL, PA_CONTEXT_NOAUTOSPAWN, NULL) < 0) goto fail;
    uint64_t deadline = now_ms() + (timeout_ms ? timeout_ms : BAM_PA_TIMEOUT_MS);
    while (pa_context_get_state(s->context) != PA_CONTEXT_READY) {
        pa_context_state_t state = pa_context_get_state(s->context);
        if (state == PA_CONTEXT_FAILED || state == PA_CONTEXT_TERMINATED || now_ms() >= deadline)
            goto fail;
        int result = 0;
        if (pa_mainloop_iterate(s->loop, 0, &result) < 0) goto fail;
        usleep(2000);
    }
    return s;
fail:
    bam_pa_close(s);
    return NULL;
}
int bam_pa_list(struct bam_pa_session *s, struct bam_pa_info *out,
                size_t capacity, size_t *count, unsigned timeout_ms) {
    if (!s || !count || (capacity && !out)) return 1;
    *count = 0;
    if (bam_pa_poll(s)) return 5;
    struct bam_pa_query q = { .items = out, .cap = capacity };
    pa_operation *op = pa_context_get_sink_input_info_list(
        s->context, bam_pa_info_cb, &q);
    int result = bam_pa_wait(s, op, &q.finished, timeout_ms);
    if (result) return result;
    if (q.error) return 8;
    *count = q.count;
    return 0;
}
int bam_pa_read(struct bam_pa_session *s, uint32_t index,
                struct bam_pa_info *out, unsigned timeout_ms) {
    if (!s || !out) return 1;
    if (bam_pa_poll(s)) return 5;
    struct bam_pa_query q = { .items = out, .cap = 1 };
    pa_operation *op = pa_context_get_sink_input_info(
        s->context, index, bam_pa_info_cb, &q);
    int result = bam_pa_wait(s, op, &q.finished, timeout_ms);
    if (result) return result;
    if (q.error) return 4;
    return q.count == 1 ? 0 : 4;
}
int bam_pa_set(struct bam_pa_session *s, uint32_t index,
               int is_mute, float value, unsigned timeout_ms) {
    if (!s) return 1;
    if ((!is_mute && (!isfinite(value) || value < 0.f || value > 1.f)) ||
        (is_mute && value != 0.f && value != 1.f)) return 2;
    struct bam_pa_info before = {0};
    int result = bam_pa_read(s, index, &before, timeout_ms);
    if (result) return result;
    struct bam_pa_success done = {0};
    pa_operation *op;
    if (is_mute) {
        op = pa_context_set_sink_input_mute(
            s->context, index, value != 0.f, bam_pa_success_cb, &done);
    } else {
        if (before.channels == 0 || before.channels > PA_CHANNELS_MAX) return 2;
        pa_cvolume volume;
        pa_cvolume_set(&volume, before.channels, pa_sw_volume_from_linear(value));
        op = pa_context_set_sink_input_volume(
            s->context, index, &volume, bam_pa_success_cb, &done);
    }
    result = bam_pa_wait(s, op, &done.finished, timeout_ms);
    if (result) return result;
    if (!done.success) return 7;
    struct bam_pa_info observed = {0};
    result = bam_pa_read(s, index, &observed, timeout_ms);
    if (result) return result;
    if (is_mute) return observed.mute == (value != 0.f) ? 0 : 15;
    return isfinite(observed.gain) && fabsf(observed.gain - value) <= 0.015f ? 0 : 15;
}

/* Audio routing: permit only dedicated BAM virtual sinks, never hardware sinks.
 * The stream can have one target sink at a time; true simultaneous Dual Mix
 * will require additional PipeWire links or loopback streams.
 */
#include <string.h>
#include <stdio.h>
struct bam_sink_lookup {
    uint32_t index;
    int found;
    int finished;
};
static void bam_sink_lookup_cb(pa_context *c, const pa_sink_info *info,
                               int eol, void *userdata) {
    (void)c;
    struct bam_sink_lookup *q = userdata;
    if (eol) { q->finished=1; return; }
    if (!info) { q->finished=1; return; }
    q->index=info->index;
    q->found=1;
}
struct bam_stream_sink_lookup {
    uint32_t sink;
    int found;
    int finished;
};
static void bam_stream_sink_cb(pa_context *c, const pa_sink_input_info *info,
                               int eol, void *userdata) {
    (void)c;
    struct bam_stream_sink_lookup *q = userdata;
    if (eol) { q->finished=1; return; }
    if (!info) { q->finished=1; return; }
    q->sink=info->sink;
    q->found=1;
}
static const char *bam_bus_name(unsigned bus) {
    return bus==0 ? "bam_monitor" : bus==1 ? "bam_stream" : NULL;
}
int bam_pa_bus_index(struct bam_pa_session *s, unsigned bus,
                     uint32_t *index, unsigned timeout_ms) {
    const char *name=bam_bus_name(bus);
    if (!s || !index || !name) return 2;
    if (bam_pa_poll(s)) return 5;
    struct bam_sink_lookup q={0};
    pa_operation *op=pa_context_get_sink_info_by_name(
        s->context,name,bam_sink_lookup_cb,&q);
    int code=bam_pa_wait(s,op,&q.finished,timeout_ms);
    if (code) return code;
    if (!q.found) return 4;
    *index=q.index;
    return 0;
}
int bam_pa_route(struct bam_pa_session *s, uint32_t input, unsigned bus,
                 uint32_t *observed_sink, unsigned timeout_ms) {
    if (!s || !observed_sink || !bam_bus_name(bus)) return 2;
    /* Confirm that both the stream and the target bus currently exist. */
    struct bam_pa_info before={0};
    int code=bam_pa_read(s,input,&before,timeout_ms);
    if (code) return code;
    uint32_t target=0;
    code=bam_pa_bus_index(s,bus,&target,timeout_ms);
    if (code) return code;
    struct bam_pa_success done={0};
    pa_operation *op=pa_context_move_sink_input_by_index(
        s->context,input,target,bam_pa_success_cb,&done);
    code=bam_pa_wait(s,op,&done.finished,timeout_ms);
    if (code) return code;
    if (!done.success) {
        int err = pa_context_errno(s->context);
        fprintf(stderr, "BAM route rejected: input=%u target=%u pulse_errno=%d (%s)\n",
                input, target, err, pa_strerror(err));
        return 7;
    }
    struct bam_stream_sink_lookup checked={0};
    op=pa_context_get_sink_input_info(s->context,input,
                                       bam_stream_sink_cb,&checked);
    code=bam_pa_wait(s,op,&checked.finished,timeout_ms);
    if (code) return code;
    if (!checked.found || checked.sink != target) return 15;
    *observed_sink=checked.sink;
    return 0;
}
