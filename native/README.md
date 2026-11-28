Experimental SPA Props encoder. This code is not linked to Rust and does not modify audio. Compile-check on a Linux development host:

```sh
cc -std=gnu11 -Wall -Wextra $(pkg-config --cflags libspa-0.2) -c native/props.c -o /tmp/bam-props.o
```

Binding the target node proxy, submitting parameters, subscribing to updates and confirming actual server values are future work.
