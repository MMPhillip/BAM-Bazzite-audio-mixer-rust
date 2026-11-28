/* Silent PulseAudio playback stream; only for the isolated CI runtime. */
#define _DEFAULT_SOURCE
#include <pulse/simple.h>
#include <pulse/error.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static volatile sig_atomic_t stopped=0;
static void on_term(int sig){(void)sig;stopped=1;}
int main(void) {
    signal(SIGTERM,on_term);
    signal(SIGINT,on_term);
    const pa_sample_spec spec={.format=PA_SAMPLE_S16LE,.rate=48000,.channels=2};
    int error=0;
    pa_simple *stream=pa_simple_new(
        NULL, "BAM pulse CI source", PA_STREAM_PLAYBACK,
        "bam_ci_sink", "BAM isolated silent stream", &spec, NULL, NULL, &error);
    if (!stream) {
        fprintf(stderr,"pa_simple_new: %s\n",pa_strerror(error));
        return 2;
    }
    uint8_t silence[8192]={0};
    while (!stopped) {
        if (pa_simple_write(stream,silence,sizeof(silence),&error)<0) {
            fprintf(stderr,"pa_simple_write: %s\n",pa_strerror(error));
            pa_simple_free(stream);
            return 3;
        }
    }
    pa_simple_free(stream);
    return 0;
}
