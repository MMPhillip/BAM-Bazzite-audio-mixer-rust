/* Synthetic, silent playback stream for the isolated CI PipeWire instance.
 * It must never connect to the host's audio server. Controlled by test env.
 */
#include <pipewire/pipewire.h>
#include <spa/param/audio/format-utils.h>
#include <stdio.h>
#include <stdint.h>

struct test_app {
    struct pw_main_loop *loop;
    struct pw_stream *stream;
};
static void state_changed(void *data, enum pw_stream_state old,
                          enum pw_stream_state state, const char *error) {
    (void)data; (void)old;
    fprintf(stderr, "BAM synthetic stream: %s%s%s\n",
            pw_stream_state_as_string(state),
            error ? " - " : "", error ? error : "");
    fflush(stderr);
}
static const struct pw_stream_events events = {
    PW_VERSION_STREAM_EVENTS, .state_changed = state_changed,
};
int main(int argc, char **argv) {
    pw_init(&argc, &argv);
    struct test_app app = {0};
    app.loop = pw_main_loop_new(NULL);
    if (!app.loop) return 2;
    app.stream = pw_stream_new_simple(
        pw_main_loop_get_loop(app.loop),
        "BAM Synthetic CI",
        pw_properties_new(
            PW_KEY_MEDIA_TYPE, "Audio",
            PW_KEY_MEDIA_CATEGORY, "Playback",
            PW_KEY_MEDIA_ROLE, "Test",
            PW_KEY_APP_NAME, "BAM isolated CI",
            PW_KEY_NODE_NAME, "bam-ci-synthetic-stream",
            NULL),
        &events, &app);
    if (!app.stream) return 3;
    union { uint64_t alignment; uint8_t bytes[1024]; } storage = {0};
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(
        storage.bytes, sizeof(storage.bytes));
    const struct spa_pod *formats[] = {
        spa_format_audio_raw_build(
            &builder, SPA_PARAM_EnumFormat,
            &SPA_AUDIO_INFO_RAW_INIT(
                .format = SPA_AUDIO_FORMAT_F32,
                .rate = 48000,
                .channels = 2))
    };
    if (!formats[0] || pw_stream_connect(
            app.stream, PW_DIRECTION_OUTPUT, PW_ID_ANY,
            PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS,
            formats, 1) < 0) {
        fprintf(stderr, "BAM synthetic stream failed to connect\n");
        return 4;
    }
    fprintf(stderr, "BAM synthetic stream started\n");
    fflush(stderr);
    pw_main_loop_run(app.loop);
    pw_stream_destroy(app.stream);
    pw_main_loop_destroy(app.loop);
    pw_deinit();
    return 0;
}
