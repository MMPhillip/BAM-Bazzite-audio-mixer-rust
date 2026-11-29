/* Synthetic stream targeting BAM's Rust-created virtual sink in isolated CI.
 * No sound is emitted, no host PipeWire endpoint is accessed.
 * The test asserts actual Link objects, rather than trusting target.object.
 */
#include <pipewire/pipewire.h>
#include <spa/param/audio/format-utils.h>
#include <stdio.h>
#include <stdint.h>
static void state_changed(void *data, enum pw_stream_state old,
                          enum pw_stream_state state, const char *error) {
    (void)data;
    (void)old;
    fprintf(stderr, "BAM isolated link test: %s%s%s\n",
            pw_stream_state_as_string(state), error ? " - " : "",
            error ? error : "");
    fflush(stderr);
}
static const struct pw_stream_events events = {
    PW_VERSION_STREAM_EVENTS, .state_changed = state_changed,
};
int main(int argc,char **argv) {
    pw_init(&argc,&argv);
    struct pw_main_loop *loop=pw_main_loop_new(NULL);
    if (!loop) return 2;
    const char *initial_target =
        (argc > 1 && argv[1][0] == '2')
        ? "BAM_channel_0000000000000002"
        : "BAM_channel_0000000000000001";
    struct pw_stream *stream=pw_stream_new_simple(
        pw_main_loop_get_loop(loop), "BAM Rust Graph Test",
        pw_properties_new(
            PW_KEY_MEDIA_TYPE, "Audio",
            PW_KEY_MEDIA_CATEGORY, "Playback",
            PW_KEY_MEDIA_ROLE, "Test",
            PW_KEY_NODE_NAME, (argc > 1 && argv[1][0] == '2')
                ? "bam-ci-secondary-stream" : "bam-ci-target-stream",
            PW_KEY_APP_NAME, "BAM isolated routing validation",
            "application.id", "org.bam.Test",
            "target.object", initial_target,
            NULL),
        &events, NULL);
    if (!stream) return 3;
    union {uint64_t alignment;uint8_t bytes[1024];} storage={0};
    struct spa_pod_builder builder=SPA_POD_BUILDER_INIT(storage.bytes,sizeof(storage.bytes));
    const struct spa_pod *formats[]={
        spa_format_audio_raw_build(
            &builder, SPA_PARAM_EnumFormat,
            &SPA_AUDIO_INFO_RAW_INIT(
                .format=SPA_AUDIO_FORMAT_F32,
                .rate=48000, .channels=2))
    };
    if (!formats[0] || pw_stream_connect(
        stream,PW_DIRECTION_OUTPUT,PW_ID_ANY,
        PW_STREAM_FLAG_AUTOCONNECT|PW_STREAM_FLAG_MAP_BUFFERS,
        formats,1)<0) return 4;
    fprintf(stderr,"BAM isolated target stream ready\n");
    fflush(stderr);
    pw_main_loop_run(loop);
    pw_stream_destroy(stream);
    pw_main_loop_destroy(loop);
    pw_deinit();
    return 0;
}
