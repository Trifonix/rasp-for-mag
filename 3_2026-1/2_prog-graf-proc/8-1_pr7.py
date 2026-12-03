# Практическая работа 7. Константная и текстурная память.
# Запуск из этой папки: python pr7.py
#
# Ядра на CUDA C компилируются NVRTC и считаются на GPU через драйвер CUDA.
# В CUDA 12 ссылки texture<> из методички удалены, поэтому текстура задаётся
# объектом: tex1Dfetch — линейная память, tex1D — CUDA-массив.

import math
import os
import re
import sys
from array import array
from ctypes import (
    POINTER,
    Structure,
    Union,
    addressof,
    byref,
    c_char_p,
    c_float,
    c_int,
    c_size_t,
    c_uint,
    c_uint64,
    c_void_p,
    create_string_buffer,
)
from pathlib import Path

import ctypes

BS = 256
CONST_N = 8192  # два массива float: 2 * 8192 * 4 = 64 КБ, предел константной памяти

KERNELS = r"""
#define BS 256

__device__ float block_sum(float v) {
    __shared__ float s[BS];
    int tid = threadIdx.x;
    s[tid] = v;
    __syncthreads();
    for (int stride = BS / 2; stride > 0; stride >>= 1) {
        if (tid < stride) s[tid] += s[tid + stride];
        __syncthreads();
    }
    return s[0];
}

extern "C" __constant__ float c_a[8192];
extern "C" __constant__ float c_b[8192];

extern "C" __global__ void dot_const(float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float v = (i < n) ? c_a[i] * c_b[i] : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}

extern "C" __global__ void dot_global(const float *a, const float *b,
                                     float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float v = (i < n) ? a[i] * b[i] : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}

extern "C" __global__ void integrate(cudaTextureObject_t tex, float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float v = (i < n) ? tex1Dfetch<float>(tex, i) : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}

extern "C" __global__ void dot_lin_lin(cudaTextureObject_t ta, cudaTextureObject_t tb,
                                      float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float v = (i < n) ? tex1Dfetch<float>(ta, i) * tex1Dfetch<float>(tb, i) : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}

extern "C" __global__ void dot_arr_arr(cudaTextureObject_t ta, cudaTextureObject_t tb,
                                      float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float x = (float)i;
    float v = (i < n) ? tex1D<float>(ta, x) * tex1D<float>(tb, x) : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}

extern "C" __global__ void dot_arr_lin(cudaTextureObject_t ta, cudaTextureObject_t tb,
                                      float *partial, int n) {
    int i = blockIdx.x * BS + threadIdx.x;
    float v = (i < n) ? tex1D<float>(ta, (float)i) * tex1Dfetch<float>(tb, i) : 0.f;
    float sum = block_sum(v);
    if (threadIdx.x == 0) partial[blockIdx.x] = sum;
}
"""


class ArrDesc(Structure):
    _fields_ = [
        ("Width", c_size_t),
        ("Height", c_size_t),
        ("Format", c_int),
        ("NumChannels", c_uint),
    ]


class ResArray(Structure):
    _fields_ = [("hArray", c_void_p)]


class ResMip(Structure):
    _fields_ = [("hMip", c_void_p)]


class ResLin(Structure):
    _fields_ = [
        ("devPtr", c_uint64),
        ("format", c_int),
        ("numChannels", c_uint),
        ("sizeInBytes", c_size_t),
    ]


class ResPitch(Structure):
    _fields_ = [
        ("devPtr", c_uint64),
        ("format", c_int),
        ("numChannels", c_uint),
        ("width", c_size_t),
        ("height", c_size_t),
        ("pitchInBytes", c_size_t),
    ]


class ResReserved(Structure):
    _fields_ = [("reserved", c_int * 32)]


class ResUnion(Union):
    _fields_ = [
        ("array", ResArray),
        ("mipmap", ResMip),
        ("linear", ResLin),
        ("pitch2D", ResPitch),
        ("reserved", ResReserved),
    ]


class ResDesc(Structure):
    _fields_ = [("resType", c_int), ("res", ResUnion), ("flags", c_uint)]


class TexDesc(Structure):
    _fields_ = [
        ("addressMode", c_int * 3),
        ("filterMode", c_int),
        ("flags", c_uint),
        ("maxAnisotropy", c_uint),
        ("mipmapFilterMode", c_int),
        ("mipmapLevelBias", c_float),
        ("minMipmapLevelClamp", c_float),
        ("maxMipmapLevelClamp", c_float),
        ("borderColor", c_float * 4),
        ("reserved", c_int * 12),
    ]


def find_nvrtc():
    candidates = [
        Path(sys.prefix) / "Lib" / "site-packages" / "nvidia" / "cuda_nvrtc" / "bin",
        Path(__file__).resolve().parent / "cuda",
    ]
    for path in candidates:
        if (path / "nvrtc64_120_0.dll").exists():
            return path
    raise SystemExit(
        "Не найден nvrtc64_120_0.dll. Нужен пакет nvidia-cuda-nvrtc рядом с этим Python."
    )


class Gpu:
    def __init__(self):
        nvrtc_dir = find_nvrtc()
        os.environ["PATH"] = str(nvrtc_dir) + os.pathsep + os.environ.get("PATH", "")
        os.add_dll_directory(str(nvrtc_dir))
        ctypes.WinDLL("kernel32").SetDllDirectoryW(str(nvrtc_dir))
        self.nvrtc = ctypes.CDLL(str(nvrtc_dir / "nvrtc64_120_0.dll"))
        self.cuda = ctypes.WinDLL("nvcuda.dll")
        self._bind()
        self._check(self.cuInit(0), "cuInit")
        dev = c_int()
        self._check(self.cuDeviceGet(byref(dev), 0), "cuDeviceGet")
        self.dev = dev.value
        self.ctx = c_void_p()
        self._check(self.cuCtxCreate(byref(self.ctx), 0, self.dev), "cuCtxCreate")
        self.mod = None
        self.fns = {}
        self.start = c_void_p()
        self.end = c_void_p()
        self._check(self.cuEventCreate(byref(self.start), 0), "event")
        self._check(self.cuEventCreate(byref(self.end), 0), "event")

    def _bind(self):
        n = self.nvrtc
        n.nvrtcCreateProgram.argtypes = [
            POINTER(c_void_p), c_char_p, c_char_p, c_int, POINTER(c_char_p), POINTER(c_char_p)
        ]
        n.nvrtcCreateProgram.restype = c_int
        n.nvrtcCompileProgram.argtypes = [c_void_p, c_int, POINTER(c_char_p)]
        n.nvrtcCompileProgram.restype = c_int
        n.nvrtcGetPTXSize.argtypes = [c_void_p, POINTER(c_size_t)]
        n.nvrtcGetPTXSize.restype = c_int
        n.nvrtcGetPTX.argtypes = [c_void_p, c_char_p]
        n.nvrtcGetPTX.restype = c_int
        n.nvrtcGetProgramLogSize.argtypes = [c_void_p, POINTER(c_size_t)]
        n.nvrtcGetProgramLogSize.restype = c_int
        n.nvrtcGetProgramLog.argtypes = [c_void_p, c_char_p]
        n.nvrtcGetProgramLog.restype = c_int

        def api(name, restype, argtypes):
            fn = getattr(self.cuda, name)
            fn.restype = restype
            fn.argtypes = argtypes
            return fn

        self.cuInit = api("cuInit", c_int, [c_uint])
        self.cuDeviceGet = api("cuDeviceGet", c_int, [POINTER(c_int), c_int])
        self.cuDeviceGetName = api("cuDeviceGetName", c_int, [c_char_p, c_int, c_int])
        self.cuDeviceGetAttribute = api(
            "cuDeviceGetAttribute", c_int, [POINTER(c_int), c_int, c_int]
        )
        self.cuCtxCreate = api("cuCtxCreate_v2", c_int, [POINTER(c_void_p), c_uint, c_int])
        self.cuCtxSynchronize = api("cuCtxSynchronize", c_int, [])
        self.cuModuleLoadData = api("cuModuleLoadData", c_int, [POINTER(c_void_p), c_char_p])
        self.cuModuleGetFunction = api(
            "cuModuleGetFunction", c_int, [POINTER(c_void_p), c_void_p, c_char_p]
        )
        self.cuModuleGetGlobal = api(
            "cuModuleGetGlobal_v2",
            c_int,
            [POINTER(c_uint64), POINTER(c_size_t), c_void_p, c_char_p],
        )
        self.cuMemAlloc = api("cuMemAlloc_v2", c_int, [POINTER(c_uint64), c_size_t])
        self.cuMemcpyHtoD = api("cuMemcpyHtoD_v2", c_int, [c_uint64, c_void_p, c_size_t])
        self.cuMemcpyDtoH = api("cuMemcpyDtoH_v2", c_int, [c_void_p, c_uint64, c_size_t])
        self.cuLaunchKernel = api(
            "cuLaunchKernel",
            c_int,
            [
                c_void_p,
                c_uint, c_uint, c_uint,
                c_uint, c_uint, c_uint,
                c_uint, c_void_p, POINTER(c_void_p), c_void_p,
            ],
        )
        self.cuGetErrorName = api("cuGetErrorName", c_int, [c_int, POINTER(c_char_p)])
        self.cuGetErrorString = api("cuGetErrorString", c_int, [c_int, POINTER(c_char_p)])
        self.cuEventCreate = api("cuEventCreate", c_int, [POINTER(c_void_p), c_uint])
        self.cuEventRecord = api("cuEventRecord", c_int, [c_void_p, c_void_p])
        self.cuEventSynchronize = api("cuEventSynchronize", c_int, [c_void_p])
        self.cuEventElapsedTime = api(
            "cuEventElapsedTime", c_int, [POINTER(c_float), c_void_p, c_void_p]
        )
        self.cuArrayCreate = api("cuArrayCreate_v2", c_int, [POINTER(c_void_p), c_void_p])
        self.cuMemcpyHtoA = api(
            "cuMemcpyHtoA_v2", c_int, [c_void_p, c_size_t, c_void_p, c_size_t]
        )
        self.cuTexObjectCreate = api(
            "cuTexObjectCreate", c_int, [POINTER(c_uint64), c_void_p, c_void_p, c_void_p]
        )

    def _check(self, rc, what):
        if rc == 0:
            return
        name = c_char_p()
        text = c_char_p()
        self.cuGetErrorName(rc, byref(name))
        self.cuGetErrorString(rc, byref(text))
        raise SystemExit(f"{what}: {name.value.decode()} — {text.value.decode()}")

    def device_label(self):
        buf = create_string_buffer(128)
        self._check(self.cuDeviceGetName(buf, 128, self.dev), "cuDeviceGetName")
        major = c_int()
        minor = c_int()
        self._check(self.cuDeviceGetAttribute(byref(major), 75, self.dev), "cc major")
        self._check(self.cuDeviceGetAttribute(byref(minor), 76, self.dev), "cc minor")
        return f"{buf.value.decode()} (CC {major.value}.{minor.value})"

    def compile(self, source):
        prog = c_void_p()
        rc = self.nvrtc.nvrtcCreateProgram(
            byref(prog), source.encode(), b"kernels.cu", 0, None, None
        )
        if rc != 0:
            raise SystemExit(f"nvrtcCreateProgram: {rc}")
        opts = (c_char_p * 1)(b"--gpu-architecture=compute_50")
        rc = self.nvrtc.nvrtcCompileProgram(prog, 1, opts)
        logsz = c_size_t()
        self.nvrtc.nvrtcGetProgramLogSize(prog, byref(logsz))
        log = create_string_buffer(max(logsz.value, 1))
        self.nvrtc.nvrtcGetProgramLog(prog, log)
        if rc != 0:
            raise SystemExit(log.value.decode(errors="replace"))
        ptxsz = c_size_t()
        self.nvrtc.nvrtcGetPTXSize(prog, byref(ptxsz))
        buf = create_string_buffer(ptxsz.value)
        self.nvrtc.nvrtcGetPTX(prog, buf)
        # Драйвер 12.2 не принимает PTX ISA 8.8 от NVRTC 12.9.
        # Набор команд ядер старый, поэтому версия ISA понижается до 7.8.
        ptx = re.sub(r"(?m)^\.version\s+\d+\.\d+", ".version 7.8", buf.value.decode(), count=1)
        self.mod = c_void_p()
        self._check(self.cuModuleLoadData(byref(self.mod), ptx.encode() + b"\0"), "cuModuleLoadData")
        for name in (
            "dot_const", "dot_global", "integrate", "dot_lin_lin", "dot_arr_arr", "dot_arr_lin",
        ):
            fn = c_void_p()
            self._check(
                self.cuModuleGetFunction(byref(fn), self.mod, name.encode()),
                name,
            )
            self.fns[name] = fn

    def symbol(self, name):
        ptr = c_uint64()
        size = c_size_t()
        self._check(
            self.cuModuleGetGlobal(byref(ptr), byref(size), self.mod, name.encode()),
            name,
        )
        return ptr.value, size.value

    def alloc(self, nbytes):
        ptr = c_uint64()
        self._check(self.cuMemAlloc(byref(ptr), nbytes), "cuMemAlloc")
        return ptr.value

    def copy_htod(self, dst, data):
        buf = data if isinstance(data, (bytes, bytearray)) else bytes(data)
        self._check(self.cuMemcpyHtoD(dst, buf, len(buf)), "cuMemcpyHtoD")

    def copy_dtoh_f32(self, src, count):
        raw = create_string_buffer(count * 4)
        self._check(self.cuMemcpyDtoH(raw, src, count * 4), "cuMemcpyDtoH")
        return array("f", raw.raw)

    def _tex_desc(self):
        td = TexDesc()
        td.addressMode[0] = 1  # clamp
        td.filterMode = 0  # point
        td.flags = 0  # ненормированные координаты, cudaReadModeElementType
        return td

    def linear_texture(self, host_bytes):
        dev = self.alloc(len(host_bytes))
        self.copy_htod(dev, host_bytes)
        rd = ResDesc()
        rd.resType = 0x02  # CU_RESOURCE_TYPE_LINEAR
        rd.res.linear.devPtr = dev
        rd.res.linear.format = 0x20  # float
        rd.res.linear.numChannels = 1
        rd.res.linear.sizeInBytes = len(host_bytes)
        tex = c_uint64()
        self._check(
            self.cuTexObjectCreate(byref(tex), byref(rd), byref(self._tex_desc()), None),
            "linear texture",
        )
        return tex.value

    def array_texture(self, host_bytes, n):
        desc = ArrDesc(n, 0, 0x20, 1)
        arr = c_void_p()
        self._check(self.cuArrayCreate(byref(arr), byref(desc)), "cuArrayCreate")
        self._check(self.cuMemcpyHtoA(arr, 0, host_bytes, len(host_bytes)), "cuMemcpyHtoA")
        rd = ResDesc()
        rd.resType = 0x00  # CU_RESOURCE_TYPE_ARRAY
        rd.res.array.hArray = arr
        tex = c_uint64()
        self._check(
            self.cuTexObjectCreate(byref(tex), byref(rd), byref(self._tex_desc()), None),
            "array texture",
        )
        return tex.value

    def launch(self, name, u64_args, n, partial):
        holders = [c_uint64(v) for v in u64_args]
        holders.append(c_uint64(partial))
        holders.append(c_int(n))
        params = (c_void_p * len(holders))(*(addressof(h) for h in holders))
        blocks = (n + BS - 1) // BS
        self._check(
            self.cuLaunchKernel(
                self.fns[name], blocks, 1, 1, BS, 1, 1, 0, None, params, None
            ),
            name,
        )
        return holders

    def sync(self):
        self._check(self.cuCtxSynchronize(), "cuCtxSynchronize")

    def reduce(self, partial, n):
        blocks = (n + BS - 1) // BS
        parts = self.copy_dtoh_f32(partial, blocks)
        return float(sum(parts))

    def time_ms(self, once, series=7, reps=200, warmup=20):
        for _ in range(warmup):
            once()
        self.sync()
        samples = []
        for _ in range(series):
            self._check(self.cuEventRecord(self.start, None), "record")
            for _ in range(reps):
                once()
            self._check(self.cuEventRecord(self.end, None), "record")
            self._check(self.cuEventSynchronize(self.end), "sync event")
            ms = c_float()
            self._check(self.cuEventElapsedTime(byref(ms), self.start, self.end), "elapsed")
            samples.append(ms.value / reps)
        # Минимум серии отсекает всплески планировщика WDDM.
        return min(samples)


def make_vectors(n):
    """Вымышленные векторы: a[i] = 1, b[i] = (i mod 10) * 0.25."""
    a = array("f", [1.0]) * n
    b = array("f", [(i % 10) * 0.25 for i in range(n)])
    return a, b


def dot_reference(n):
    period = sum((i % 10) * 0.25 for i in range(10))  # 11.25
    q, r = divmod(n, 10)
    tail = sum((i % 10) * 0.25 for i in range(r))
    return q * period + tail


def integral_samples(n):
    """f(x) = sin(x) на [0, pi], узлы — середины частичных отрезков."""
    lo, hi = 0.0, math.pi
    step = (hi - lo) / n
    data = array("f", [math.sin(lo + (i + 0.5) * step) for i in range(n)])
    return data, step


def fmt_err(value):
    if abs(value) < 5e-6:
        return "0"
    return f"{abs(value):.3e}"


def main():
    gpu = Gpu()
    gpu.compile(KERNELS)
    partial = gpu.alloc(1024 * 4)
    print("Практическая работа 7. Константная и текстурная память")
    print(f"Устройство: {gpu.device_label()}")
    print("Векторы: a[i] = 1, b[i] = (i % 10) * 0.25")
    print("Время ядра — минимум из 7 серий по 200 запусков, без копирования и привязки.")
    print()

    print("=== Задание 1. Скалярное произведение, константная память ===")
    print(f"{'N':>8} {'GPU':>12} {'эталон':>12} {'погрешность':>12} {'const, мс':>10} {'global, мс':>10}")
    ptr_a, _ = gpu.symbol("c_a")
    ptr_b, _ = gpu.symbol("c_b")
    dev_a = gpu.alloc(CONST_N * 4)
    dev_b = gpu.alloc(CONST_N * 4)
    for n in (1024, 4096, 8192):
        a, b = make_vectors(n)
        gpu.copy_htod(ptr_a, a.tobytes())
        gpu.copy_htod(ptr_b, b.tobytes())
        gpu.copy_htod(dev_a, a.tobytes())
        gpu.copy_htod(dev_b, b.tobytes())
        gpu.launch("dot_const", [], n, partial)
        got = gpu.reduce(partial, n)
        ref = dot_reference(n)
        t_const = gpu.time_ms(lambda: gpu.launch("dot_const", [], n, partial))
        t_global = gpu.time_ms(lambda: gpu.launch("dot_global", [dev_a, dev_b], n, partial))
        gpu.launch("dot_global", [dev_a, dev_b], n, partial)
        got_g = gpu.reduce(partial, n)
        if abs(got - ref) > 0.05 or abs(got_g - ref) > 0.05:
            raise SystemExit(f"задание 1: неверный результат при N={n}: {got}, {got_g}, эталон {ref}")
        print(f"{n:8d} {got:12.4f} {ref:12.4f} {fmt_err(got - ref):>12} {t_const:10.4f} {t_global:10.4f}")
    print()

    print("=== Задание 2. Интеграл sin(x) на [0, pi], текстура (линейная память) ===")
    print("Квадратура центральных прямоугольников. Точное значение интеграла: 2")
    print(f"{'n':>8} {'GPU':>12} {'CPU':>12} {'|GPU-CPU|':>12} {'|GPU-2|':>12} {'мс':>8}")
    for n in (10, 100, 1000, 10000, 65536):
        data, step = integral_samples(n)
        tex = gpu.linear_texture(data.tobytes())
        gpu.launch("integrate", [tex], n, partial)
        got = gpu.reduce(partial, n) * step
        cpu = float(sum(data)) * step
        if abs(got - cpu) > 1e-3:
            raise SystemExit(f"задание 2: GPU {got} расходится с CPU {cpu} при n={n}")
        t_ms = gpu.time_ms(lambda: gpu.launch("integrate", [tex], n, partial))
        print(f"{n:8d} {got:12.8f} {cpu:12.8f} {fmt_err(got - cpu):>12} {fmt_err(got - 2.0):>12} {t_ms:8.4f}")
    print()

    print("=== Задание 3. Скалярное произведение, три привязки текстур ===")
    print(f"{'N':>8} {'массив+массив':>14} {'массив+лин.':>12} {'лин.+лин.':>10} {'погрешность':>12}")
    for n in (1024, 8192, 32768, 65536):
        a, b = make_vectors(n)
        ref = dot_reference(n)
        aa = gpu.array_texture(a.tobytes(), n)
        ba = gpu.array_texture(b.tobytes(), n)
        al = gpu.linear_texture(a.tobytes())
        bl = gpu.linear_texture(b.tobytes())
        modes = (
            ("dot_arr_arr", [aa, ba]),
            ("dot_arr_lin", [aa, bl]),
            ("dot_lin_lin", [al, bl]),
        )
        times = []
        worst = 0.0
        for name, args in modes:
            gpu.launch(name, args, n, partial)
            got = gpu.reduce(partial, n)
            worst = max(worst, abs(got - ref))
            if abs(got - ref) > 0.1:
                raise SystemExit(f"задание 3: {name} N={n}: {got} != {ref}")
            times.append(gpu.time_ms(lambda name=name, args=args: gpu.launch(name, args, n, partial)))
        print(
            f"{n:8d} {times[0]:14.4f} {times[1]:12.4f} {times[2]:10.4f} {fmt_err(worst):>12}"
        )
    print()
    print("Готово.")


if __name__ == "__main__":
    main()
