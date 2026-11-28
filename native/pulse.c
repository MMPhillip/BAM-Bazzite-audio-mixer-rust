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
#include <stdio.h>
#include <ctype.h>
#define BAM_OUTPUT_NAME_SIZE 160
#define BAM_BUS_NAME_SIZE 96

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
    uint32_t owned_monitor;
    uint32_t owned_stream;
    uint32_t owned_bridge;
    uint32_t owned_headphone_bridge;
    char headphone_sink[BAM_OUTPUT_NAME_SIZE];
    char monitor_name[BAM_BUS_NAME_SIZE];
    char stream_name[BAM_BUS_NAME_SIZE];
};
struct bam_pa_query {
    struct bam_pa_info *items;
    size_t cap;
    size_t count;
    int finished;
    int error;
};
struct bam_pa_success { int finished; int success; };
/* The three IDs are kept only for modules successfully created by this session. */
int bam_pa_dual_stop(struct bam_pa_session *s, unsigned timeout_ms);
int bam_pa_monitor_detach(struct bam_pa_session *s, unsigned timeout_ms);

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
    if (s->context && pa_context_get_state(s->context)==PA_CONTEXT_READY) {
        (void)bam_pa_dual_stop(s,500);
    }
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
    s->owned_monitor=PA_INVALID_INDEX;
    s->owned_stream=PA_INVALID_INDEX;
    s->owned_bridge=PA_INVALID_INDEX;
    s->owned_headphone_bridge=PA_INVALID_INDEX;
    /* A new unpredictable-in-practice name per daemon session avoids stealing
     * old BAM/Python sinks or claiming abandoned modules after a crash. */
    struct timespec stamp={0};
    if (clock_gettime(CLOCK_MONOTONIC,&stamp)!=0) goto fail;
    unsigned long long unique=(unsigned long long)stamp.tv_sec*1000000000ULL+(unsigned long long)stamp.tv_nsec;
    int n=snprintf(s->monitor_name,sizeof(s->monitor_name),
                   "bam_rust_%ld_%llu_monitor",(long)getpid(),unique);
    if (n<0 || (size_t)n>=sizeof(s->monitor_name)) goto fail;
    n=snprintf(s->stream_name,sizeof(s->stream_name),
               "bam_rust_%ld_%llu_stream",(long)getpid(),unique);
    if (n<0 || (size_t)n>=sizeof(s->stream_name)) goto fail;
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
static const char *bam_bus_name(const struct bam_pa_session *s,unsigned bus) {
    if (!s) return NULL;
    return bus==0 ? s->monitor_name : bus==1 ? s->stream_name : NULL;
}
int bam_pa_bus_index(struct bam_pa_session *s, unsigned bus,
                     uint32_t *index, unsigned timeout_ms) {
    const char *name=bam_bus_name(s,bus);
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
    if (!s || !observed_sink || !bam_bus_name(s,bus)) return 2;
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

/*
 * Experimental opt-in Dual Mix topology:
 *   application -> BAM Monitor null sink
 *               -> monitor source -> loopback -> BAM Stream null sink
 * This mirrors the Monitor BUS mix, not arbitrary hardware and not an
 * independent per-application mix. No subprocesses or physical sink writes.
 */
struct bam_pa_dual_info {
    uint32_t monitor_sink;
    uint32_t stream_sink;
    uint32_t bridge_module;
    char monitor_name[BAM_BUS_NAME_SIZE];
    char stream_name[BAM_BUS_NAME_SIZE];
};
struct bam_module_load {
    uint32_t id;
    int finished;
};
static void bam_module_load_cb(pa_context *ctx,uint32_t idx,void *userdata) {
    (void)ctx;
    struct bam_module_load *q=userdata;
    q->id=idx;
    q->finished=1;
}
static int bam_module_load_named(struct bam_pa_session *s,
                                 const char *name,const char *args,
                                 uint32_t *id,unsigned timeout_ms) {
    if (bam_pa_poll(s)) return 5;
    struct bam_module_load q={.id=PA_INVALID_INDEX};
    pa_operation *op=pa_context_load_module(
        s->context,name,args,bam_module_load_cb,&q);
    int code=bam_pa_wait(s,op,&q.finished,timeout_ms);
    if (code) return code;
    if (q.id==PA_INVALID_INDEX) return 7;
    *id=q.id;
    return 0;
}
static int bam_module_unload_owned(struct bam_pa_session *s,
                                   uint32_t *id,unsigned timeout_ms) {
    if (*id==PA_INVALID_INDEX) return 0;
    if (bam_pa_poll(s)) return 5;
    struct bam_pa_success done={0};
    pa_operation *op=pa_context_unload_module(
        s->context,*id,bam_pa_success_cb,&done);
    int code=bam_pa_wait(s,op,&done.finished,timeout_ms);
    if (code) return code;
    if (!done.success) return 7;
    *id=PA_INVALID_INDEX;
    return 0;
}
static int bam_wait_for_bus(struct bam_pa_session *s,unsigned bus,
                            uint32_t *index,unsigned timeout_ms) {
    uint64_t deadline=now_ms()+(timeout_ms?timeout_ms:BAM_PA_TIMEOUT_MS);
    int code=4;
    do {
        code=bam_pa_bus_index(s,bus,index,timeout_ms);
        if (code!=4) return code;
        usleep(10000);
    } while(now_ms()<deadline);
    return code;
}
struct bam_module_presence {int finished;int found;};
static void bam_module_info_cb(pa_context *ctx,const pa_module_info *info,
                               int eol,void *userdata) {
    (void)ctx;
    struct bam_module_presence *q=userdata;
    if (eol){q->finished=1;return;}
    if (!info){q->finished=1;return;}
    if (info->name && strcmp(info->name,"module-loopback")==0)
        q->found=1;
}
static int bam_verify_bridge(struct bam_pa_session *s,unsigned timeout_ms) {
    if (s->owned_bridge==PA_INVALID_INDEX) return 18;
    if (bam_pa_poll(s)) return 5;
    struct bam_module_presence q={0};
    pa_operation *op=pa_context_get_module_info(
        s->context,s->owned_bridge,bam_module_info_cb,&q);
    int code=bam_pa_wait(s,op,&q.finished,timeout_ms);
    if (code) return code;
    return q.found ? 0 : 15;
}
int bam_pa_dual_status(struct bam_pa_session *s,
                       struct bam_pa_dual_info *out,unsigned timeout_ms) {
    if (!s || !out) return 2;
    if (s->owned_monitor==PA_INVALID_INDEX ||
        s->owned_stream==PA_INVALID_INDEX ||
        s->owned_bridge==PA_INVALID_INDEX) return 18;
    int code=bam_verify_bridge(s,timeout_ms);
    if (code) return code;
    code=bam_pa_bus_index(s,0,&out->monitor_sink,timeout_ms);
    if (code) return code;
    code=bam_pa_bus_index(s,1,&out->stream_sink,timeout_ms);
    if (code) return code;
    if (out->monitor_sink==out->stream_sink) return 15;
    out->bridge_module=s->owned_bridge;
    snprintf(out->monitor_name,sizeof(out->monitor_name),"%s",s->monitor_name);
    snprintf(out->stream_name,sizeof(out->stream_name),"%s",s->stream_name);
    return 0;
}
int bam_pa_dual_stop(struct bam_pa_session *s,unsigned timeout_ms) {
    if (!s) return 2;
    if (s->owned_monitor==PA_INVALID_INDEX &&
        s->owned_stream==PA_INVALID_INDEX &&
        s->owned_bridge==PA_INVALID_INDEX) return 18;
    /* Never unload an externally created module. */
    int first=0;
    int code=bam_pa_monitor_detach(s,timeout_ms);
    if (code && code!=18 && !first) first=code;
    code=bam_module_unload_owned(s,&s->owned_bridge,timeout_ms);
    if (code && !first) first=code;
    code=bam_module_unload_owned(s,&s->owned_stream,timeout_ms);
    if (code && !first) first=code;
    code=bam_module_unload_owned(s,&s->owned_monitor,timeout_ms);
    if (code && !first) first=code;
    return first;
}
int bam_pa_dual_start(struct bam_pa_session *s,
                      struct bam_pa_dual_info *out,unsigned timeout_ms) {
    if (!s || !out) return 2;
    if (s->owned_monitor!=PA_INVALID_INDEX ||
        s->owned_stream!=PA_INVALID_INDEX ||
        s->owned_bridge!=PA_INVALID_INDEX) return 17;
    uint32_t existing=0;
    int code=bam_pa_bus_index(s,0,&existing,timeout_ms);
    if (code==0) return 17; /* Refuse to claim externally owned sinks. */
    if (code!=4) return code;
    code=bam_pa_bus_index(s,1,&existing,timeout_ms);
    if (code==0) return 17;
    if (code!=4) return code;
    char monitor_args[160],stream_args[160],bridge_args[360];
    int length=snprintf(monitor_args,sizeof(monitor_args),
                        "sink_name=%s",s->monitor_name);
    if (length<0 || (size_t)length>=sizeof(monitor_args)) return 2;
    length=snprintf(stream_args,sizeof(stream_args),
                    "sink_name=%s",s->stream_name);
    if (length<0 || (size_t)length>=sizeof(stream_args)) return 2;
    length=snprintf(bridge_args,sizeof(bridge_args),
                    "source=%s.monitor sink=%s latency_msec=40",
                    s->monitor_name,s->stream_name);
    if (length<0 || (size_t)length>=sizeof(bridge_args)) return 2;
    code=bam_module_load_named(s,"module-null-sink",
               monitor_args,&s->owned_monitor,timeout_ms);
    if (code) goto rollback;
    code=bam_wait_for_bus(s,0,&existing,timeout_ms);
    if (code) goto rollback;
    code=bam_module_load_named(s,"module-null-sink",
               stream_args,&s->owned_stream,timeout_ms);
    if (code) goto rollback;
    code=bam_wait_for_bus(s,1,&existing,timeout_ms);
    if (code) goto rollback;
    code=bam_module_load_named(s,"module-loopback",
               bridge_args,&s->owned_bridge,timeout_ms);
    if (code) goto rollback;
    code=bam_pa_dual_status(s,out,timeout_ms);
    if (!code) return 0;
rollback:
    (void)bam_pa_dual_stop(s,timeout_ms);
    return code;
}

/* Opt-in physical monitor output. A second loopback carries Monitor to a
 * selected ALSA or Bluetooth sink. No default device, volume, or mute changes.
 * Names are strictly validated before they become module arguments.
 */
struct bam_pa_monitor_output {
    uint32_t sink_index;
    uint32_t module_id;
    char sink_name[BAM_OUTPUT_NAME_SIZE];
};
static int bam_allowed_output(const char *name) {
    if (!name) return 0;
    if (strncmp(name,"alsa_output.",12)!=0 &&
        strncmp(name,"bluez_output.",13)!=0) return 0;
    size_t length=strnlen(name,BAM_OUTPUT_NAME_SIZE);
    if (length>=BAM_OUTPUT_NAME_SIZE || length<15) return 0;
    for (size_t i=0;i<length;i++) {
        unsigned char ch=(unsigned char)name[i];
        if (!(isalnum(ch)||ch=='_'||ch=='-'||ch=='.'||ch==':')) return 0;
    }
    return 1;
}
static int bam_lookup_named_sink(struct bam_pa_session *s,
                                  const char *name,uint32_t *index,
                                  unsigned timeout_ms) {
    if (!s || !name || !index) return 2;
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
int bam_pa_monitor_status(struct bam_pa_session *s,
                           struct bam_pa_monitor_output *out,
                           unsigned timeout_ms) {
    if (!s || !out) return 2;
    if (s->owned_headphone_bridge==PA_INVALID_INDEX) return 18;
    if (bam_pa_poll(s)) return 5;
    struct bam_module_presence q={0};
    pa_operation *op=pa_context_get_module_info(
        s->context,s->owned_headphone_bridge,bam_module_info_cb,&q);
    int code=bam_pa_wait(s,op,&q.finished,timeout_ms);
    if (code) return code;
    if (!q.found) return 15;
    code=bam_lookup_named_sink(s,s->headphone_sink,&out->sink_index,timeout_ms);
    if (code) return code;
    out->module_id=s->owned_headphone_bridge;
    snprintf(out->sink_name,sizeof(out->sink_name),"%s",s->headphone_sink);
    return 0;
}
int bam_pa_monitor_attach(struct bam_pa_session *s,const char *target,
                           struct bam_pa_monitor_output *out,
                           unsigned timeout_ms) {
    if (!s || !out || !bam_allowed_output(target)) return 2;
    if (s->owned_headphone_bridge!=PA_INVALID_INDEX) return 17;
    struct bam_pa_dual_info dual={0};
    int code=bam_pa_dual_status(s,&dual,timeout_ms);
    if (code) return code;
    uint32_t sink=0;
    code=bam_lookup_named_sink(s,target,&sink,timeout_ms);
    if (code) return code;
    if (sink==dual.monitor_sink || sink==dual.stream_sink) return 2;
    char args[440]={0};
    int n=snprintf(args,sizeof(args),
                   "source=%s.monitor sink=%s latency_msec=40",
                   s->monitor_name,target);
    if (n<0 || (size_t)n>=sizeof(args)) return 2;
    code=bam_module_load_named(s,"module-loopback",args,
                  &s->owned_headphone_bridge,timeout_ms);
    if (code) return code;
    snprintf(s->headphone_sink,sizeof(s->headphone_sink),"%s",target);
    code=bam_pa_monitor_status(s,out,timeout_ms);
    if (!code) return 0;
    (void)bam_module_unload_owned(s,&s->owned_headphone_bridge,timeout_ms);
    if (s->owned_headphone_bridge==PA_INVALID_INDEX) s->headphone_sink[0]='\0';
    return code;
}
int bam_pa_monitor_detach(struct bam_pa_session *s,unsigned timeout_ms) {
    if (!s) return 2;
    if (s->owned_headphone_bridge==PA_INVALID_INDEX) return 18;
    int code=bam_module_unload_owned(s,&s->owned_headphone_bridge,timeout_ms);
    if (!code) s->headphone_sink[0]='\0';
    return code;
}
