"""Isolated *offline* LADSPA mono host, never part of the live PipeWire graph.

Only LADSPA plugins with exactly one audio input and one audio output and up
to one control input are supported in this first validated stage. The plugin
library runs in a disposable child process, NOT in the BAM API process.
This is crash isolation, not an operating-system security sandbox. Use only
trusted Linux plugins. No automatic route/volume/plugin state changes.
"""
from __future__ import annotations

import argparse
import ctypes
import math
import os
from pathlib import Path
import resource
import struct
import subprocess
import sys
import tempfile
import wave

import plugins

PORT_INPUT = 1
PORT_OUTPUT = 2
PORT_CONTROL = 4
PORT_AUDIO = 8
MAX_DURATION = 10.0
MAX_SAMPLES = 192000 * 10
MAX_INPUT_BYTES = MAX_SAMPLES * 2


class HostError(RuntimeError):
    pass


class Descriptor(ctypes.Structure):
    """Binary LADSPA_Descriptor ABI from ladspa.h (Linux)."""


Descriptor._fields_ = [
    ("UniqueID", ctypes.c_ulong),
    ("Label", ctypes.c_char_p),
    ("Properties", ctypes.c_int),
    ("Name", ctypes.c_char_p),
    ("Maker", ctypes.c_char_p),
    ("Copyright", ctypes.c_char_p),
    ("PortCount", ctypes.c_ulong),
    ("PortDescriptors", ctypes.POINTER(ctypes.c_int)),
    ("PortNames", ctypes.POINTER(ctypes.c_char_p)),
    ("PortRangeHints", ctypes.c_void_p),
    ("ImplementationData", ctypes.c_void_p),
    ("instantiate", ctypes.c_void_p),
    ("connect_port", ctypes.c_void_p),
    ("activate", ctypes.c_void_p),
    ("run", ctypes.c_void_p),
    ("run_adding", ctypes.c_void_p),
    ("set_run_adding_gain", ctypes.c_void_p),
    ("deactivate", ctypes.c_void_p),
    ("cleanup", ctypes.c_void_p),
]
DESC_PTR = ctypes.POINTER(Descriptor)
LOAD_DESCRIPTOR = ctypes.CFUNCTYPE(DESC_PTR, ctypes.c_ulong)
INSTANTIATE = ctypes.CFUNCTYPE(ctypes.c_void_p, DESC_PTR, ctypes.c_ulong)
CONNECT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong,
                           ctypes.POINTER(ctypes.c_float))
RUN = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong)
ACTION = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


def _trusted_catalog_path(plugin_id):
    if not isinstance(plugin_id, str) or not plugin_id.startswith("ladspa:"):
        raise HostError("Somente plugins LADSPA Linux são executáveis nesta etapa")
    catalog = {entry["id"]: entry for entry in plugins.scan()}
    entry = catalog.get(plugin_id)
    if not entry or entry["format"] != "ladspa":
        raise HostError("Plugin não pertence à pasta selecionada")
    path = Path(entry["path"])
    if path.is_symlink() or not path.is_file():
        raise HostError("Plugin é um link ou não existe")
    return path.resolve(strict=True)


def _run_native(library, frames, sample_rate, gain):
    """Only invoked in a constrained child process. Segfault stays in child."""
    if not 0 < len(frames) <= MAX_SAMPLES:
        raise HostError("Quantidade de amostras inválida")
    cdll = ctypes.CDLL(str(library))
    symbol = getattr(cdll, "ladspa_descriptor", None)
    if symbol is None:
        raise HostError("Biblioteca não exporta ladspa_descriptor")
    symbol.argtypes = [ctypes.c_ulong]
    symbol.restype = DESC_PTR
    desc = symbol(0)
    if not desc:
        raise HostError("Nenhum descritor LADSPA encontrado")
    d = desc.contents
    if d.PortCount > 64 or not d.PortDescriptors:
        raise HostError("Portas LADSPA inválidas")
    if not d.instantiate or not d.connect_port or not d.run or not d.cleanup:
        raise HostError("Callbacks LADSPA obrigatórios ausentes")
    audio_inputs, audio_outputs, control_inputs, control_outputs = [], [], [], []
    for n in range(d.PortCount):
        flags = d.PortDescriptors[n]
        if flags & PORT_AUDIO:
            if flags & PORT_INPUT:
                audio_inputs.append(n)
            if flags & PORT_OUTPUT:
                audio_outputs.append(n)
        elif flags & PORT_CONTROL:
            if flags & PORT_INPUT:
                control_inputs.append(n)
            if flags & PORT_OUTPUT:
                control_outputs.append(n)
        else:
            raise HostError("Tipo de porta LADSPA desconhecido")
    if len(audio_inputs) != 1 or len(audio_outputs) != 1 or len(control_inputs) > 1:
        raise HostError("Apenas plugins LADSPA mono (1 entrada, 1 saída, até 1 controle) são suportados")
    count = len(frames)
    input_buf = (ctypes.c_float * count)(*frames)
    output_buf = (ctypes.c_float * count)()
    gain_control = ctypes.c_float(gain)
    output_controls = [(ctypes.c_float(), p) for p in control_outputs]
    instance = INSTANTIATE(d.instantiate)(desc, sample_rate)
    if not instance:
        raise HostError("Plugin não pôde ser instanciado")
    try:
        connect = CONNECT(d.connect_port)
        connect(instance, audio_inputs[0], input_buf)
        connect(instance, audio_outputs[0], output_buf)
        if control_inputs:
            connect(instance, control_inputs[0], ctypes.byref(gain_control))
        for ctl, port in output_controls:
            connect(instance, port, ctypes.byref(ctl))
        if d.activate:
            ACTION(d.activate)(instance)
        try:
            RUN(d.run)(instance, count)
        finally:
            if d.deactivate:
                ACTION(d.deactivate)(instance)
        output = [float(x) for x in output_buf]
        if not all(math.isfinite(x) for x in output):
            raise HostError("DSP retornou valores não finitos")
        return output
    finally:
        ACTION(d.cleanup)(instance)


def _worker(library, rate, frames_count, gain):
    if os.name != "posix":
        raise HostError("Host LADSPA disponível apenas em Linux")
    # Defense-in-depth resource limits before loading an untrusted shared
    # library. These limits do not confer a sandbox; plugin can still do I/O.
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    if not (8000 <= rate <= 192000 and 0 < frames_count <= MAX_SAMPLES):
        raise HostError("Formato PCM inválido")
    if not math.isfinite(gain) or not 0 <= gain <= 4:
        raise HostError("Controle fora da faixa suportada 0..4")
    expected = frames_count * 4
    payload = sys.stdin.buffer.read(expected + 1)
    if len(payload) != expected:
        raise HostError("PCM float32 incompleto")
    frames = struct.unpack("<" + "f" * frames_count, payload)
    out = _run_native(library, frames, rate, gain)
    sys.stdout.buffer.write(struct.pack("<" + "f" * len(out), *out))
    sys.stdout.buffer.flush()
    return 0


def render(plugin_id, infile, outfile, gain=1.0, timeout=8.0):
    """Render WAV to a different path. On failure, leave the original untouched.

    This is offline validation: no realtime PipeWire IO and no plugin bypass
    changes. A crashing plugin leaves no output file.
    """
    library = _trusted_catalog_path(plugin_id)
    source = Path(infile).expanduser()
    target = Path(outfile).expanduser()
    if not source.is_file() or source.is_symlink():
        raise HostError("Arquivo WAV de entrada não existe ou é um link")
    if source.resolve() == target.resolve() or target.is_symlink() or target.exists():
        raise HostError("Escolha uma saída nova, diferente da entrada, sem sobrescrever arquivos")
    if not target.parent.is_dir():
        raise HostError("Diretório de destino não existe")
    if not math.isfinite(gain) or not 0 <= gain <= 4:
        raise HostError("Controle fora de 0..4")
    if source.stat().st_size > MAX_INPUT_BYTES + 4096:
        raise HostError("Arquivo de entrada excede o limite offline")
    try:
        with wave.open(str(source), "rb") as audio:
            count = audio.getnframes()
            rate = audio.getframerate()
            if (audio.getnchannels(), audio.getsampwidth(), audio.getcomptype()) != (1, 2, "NONE"):
                raise HostError("Use WAV PCM mono, 16 bits, sem compressão")
            if not (8000 <= rate <= 192000 and 0 < count <= MAX_SAMPLES
                    and count / rate <= MAX_DURATION):
                raise HostError("WAV fora dos limites: até 10 segundos, 8–192 kHz")
            raw = audio.readframes(count)
            if len(raw) != count * 2:
                raise HostError("WAV incompleto")
    except (wave.Error, EOFError) as exc:
        raise HostError("WAV inválido") from exc
    numbers = struct.unpack("<" + "h" * count, raw)
    data = struct.pack("<" + "f" * count, *(n / 32768.0 for n in numbers))
    cmd = [sys.executable, str(Path(__file__).resolve()), "--worker",
           str(library), str(rate), str(count), str(gain)]
    try:
        result = subprocess.run(cmd, input=data, capture_output=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise HostError("Plugin excedeu o prazo e foi encerrado") from exc
    if result.returncode:
        raise HostError("Host LADSPA falhou; entrada e saída ao vivo preservadas: " +
                        result.stderr.decode("utf-8", errors="replace")[-240:])
    if len(result.stdout) != count * 4:
        raise HostError("Host LADSPA devolveu tamanho PCM incorreto")
    values = struct.unpack("<" + "f" * count, result.stdout)
    if any(not math.isfinite(v) for v in values):
        raise HostError("DSP produziu sinal inválido")
    pcm = struct.pack("<" + "h" * count,
                      *(max(-32768, min(32767, round(v * 32768))) for v in values))
    fd, path = tempfile.mkstemp(prefix=".bam-dsp-", suffix=".wav", dir=target.parent)
    try:
        os.close(fd)
        with wave.open(path, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(rate)
            audio.writeframes(pcm)
        os.link(path, target)  # O_EXCL equivalent: no overwriting a user file
        return {"output": str(target), "frames": count,
                "sample_rate": rate, "host": "ladspa-mono-offline",
                "live_pipewire_modified": False}
    finally:
        Path(path).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Host LADSPA offline e isolado")
    parser.add_argument("--worker", nargs=4, metavar=("LIBRARY", "RATE", "FRAMES", "GAIN"))
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--plugin")
    parser.add_argument("--input")
    parser.add_argument("--output")
    parser.add_argument("--gain", type=float, default=1.0)
    args = parser.parse_args()
    try:
        if args.worker:
            lib, rate, count, gain = args.worker
            return _worker(lib, int(rate), int(count), float(gain))
        if not args.render or not args.plugin or not args.input or not args.output:
            parser.error("Use --render --plugin ID --input WAV --output WAV [--gain N]")
        result = render(args.plugin, args.input, args.output, gain=args.gain)
        print("WAV processado isoladamente:", result["output"])
        print("PipeWire/BAM em execução: inalterados")
        return 0
    except (HostError, plugins.PluginError, OSError, ValueError) as exc:
        print("Host LADSPA:", str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
