"""SizeForge - ядро: разбор размера, чтение PE, добавление инертных данных, проверка.

Не зависит от GUI, поэтому полностью покрывается тестами (test_core.py).
"""
import errno
import hashlib
import os
import shutil
import struct
from collections import namedtuple
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

KB = 1024
MB = 1024 * 1024
MAX_BYTES = 64 * 1024 ** 3          # защита от опечаток: максимум 64 GB
BUF = 1 << 20                       # 1 MB
UNITS = {"Bytes": 1, "KB": KB, "MB": MB}
_ZEROS = bytes(BUF)


class PaddingError(Exception):
    """Ошибка с понятным пользователю текстом."""


class Cancelled(Exception):
    """Операция отменена пользователем."""


# ---------------------------------------------------------------- размер

def parse_size(text, unit):
    """Возвращает (байты, ошибка). Если всё хорошо - (int, "")."""
    t = (text or "").strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not t:
        return None, "Введите размер"
    if not all(c.isdigit() or c == "." for c in t) or t.count(".") > 1 or t == ".":
        return None, "Некорректное число"
    try:
        value = Decimal(t)
    except InvalidOperation:
        return None, "Некорректное число"
    if value <= 0:
        return None, "Значение должно быть больше нуля"

    exact = value * UNITS[unit]
    if unit == "Bytes" and exact != exact.to_integral_value():
        return None, "Для Bytes нужно целое число"
    rounded = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if rounded < 1:
        return None, "Слишком маленькое значение (меньше 1 байта)"
    if rounded > MAX_BYTES:
        return None, "Слишком большое значение (максимум 64 GB)"
    return rounded, ""


def fmt_size(b):
    if b < KB:
        return f"{b} B"
    if b < MB:
        return f"{b / KB:.2f}".rstrip("0").rstrip(".") + " KB"
    if b < 1024 ** 3:
        return f"{b / MB:.2f}".rstrip("0").rstrip(".") + " MB"
    return f"{b / 1024 ** 3:.2f}".rstrip("0").rstrip(".") + " GB"


def fmt_exact(b):
    return f"{b:,}".replace(",", " ") + " bytes"


def size_label(add):
    if add % MB == 0:
        return f"{add // MB}MB"
    if add % KB == 0:
        return f"{add // KB}KB"
    return f"{add}B"


def build_output_path(src, add):
    """Имя копии рядом с оригиналом: name_+5MB.exe (без перезаписи существующих)."""
    folder = os.path.dirname(src)
    stem, ext = os.path.splitext(os.path.basename(src))
    cand = os.path.join(folder, f"{stem}_+{size_label(add)}{ext}")
    i = 2
    while os.path.exists(cand):
        cand = os.path.join(folder, f"{stem}_+{size_label(add)} ({i}){ext}")
        i += 1
    return cand


# ---------------------------------------------------------------- PE

PeInfo = namedtuple("PeInfo", "is_mz is_pe is_signed")


def inspect_pe(path):
    """Только читает заголовки. is_signed - есть ли таблица сертификатов Authenticode."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size < 64 or f.read(2) != b"MZ":
                return PeInfo(False, False, False)
            f.seek(0x3C)
            pe_off = struct.unpack("<i", f.read(4))[0]
            if pe_off < 0 or pe_off + 26 > size:
                return PeInfo(True, False, False)
            f.seek(pe_off)
            if f.read(4) != b"PE\0\0":
                return PeInfo(True, False, False)
            opt = pe_off + 24
            f.seek(opt)
            magic = struct.unpack("<H", f.read(2))[0]
            dir_off = {0x20B: 112, 0x10B: 96}.get(magic)
            if dir_off is None:
                return PeInfo(True, True, False)
            sec = opt + dir_off + 4 * 8          # IMAGE_DIRECTORY_ENTRY_SECURITY
            if sec + 8 > size:
                return PeInfo(True, True, False)
            f.seek(sec)
            va, sz = struct.unpack("<II", f.read(8))
            return PeInfo(True, True, va != 0 and sz != 0)
    except OSError:
        return PeInfo(False, False, False)


# ---------------------------------------------------------------- добавление данных

Result = namedtuple("Result", "output_path original_size added_bytes final_size")


def _same_file(a, b):
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return False


def pad_file(src, dst, add, progress=None, cancel=None):
    """Копирует src в dst и дописывает ровно `add` нулевых байт.

    Оригинал открывается только на чтение. Пишем во временный файл, проверяем
    (длина, SHA-256 исходной части, нулевой хвост) и только потом переименовываем.
    progress(fraction 0..1), cancel - threading.Event.
    """
    def report(p):
        if progress:
            progress(min(1.0, p))

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise Cancelled()

    if add <= 0:
        raise PaddingError("Размер добавки должен быть больше нуля.")
    if not os.path.isfile(src):
        raise PaddingError("Исходный файл не найден.")
    if _same_file(src, dst):
        raise PaddingError("Нельзя сохранять результат поверх оригинала. Выберите другое имя файла.")

    folder = os.path.dirname(os.path.abspath(dst))
    if not os.path.isdir(folder):
        raise PaddingError("Папка для сохранения не существует.")

    orig = os.path.getsize(src)
    total = orig + add

    try:
        free = shutil.disk_usage(folder).free
        if free < total:
            raise PaddingError(
                f"Недостаточно места на диске: нужно {fmt_size(total)}, свободно {fmt_size(free)}.")
    except OSError:
        pass

    tmp = os.path.abspath(dst) + ".sizeforge.part"
    moved = False
    work = float(total) * 2
    done = 0
    try:
        # 1. копирование + нули
        sha = hashlib.sha256()
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            copied = 0
            while copied < orig:
                check_cancel()
                chunk = fin.read(min(BUF, orig - copied))
                if not chunk:
                    break
                sha.update(chunk)
                fout.write(chunk)
                copied += len(chunk)
                done += len(chunk)
                report(done / work)
            if copied != orig:
                raise PaddingError("Исходный файл изменился во время копирования. Повторите операцию.")
            left = add
            while left > 0:
                check_cancel()
                n = min(BUF, left)
                fout.write(_ZEROS[:n])
                left -= n
                done += n
                report(done / work)
            fout.flush()
            os.fsync(fout.fileno())
        src_hash = sha.digest()

        # 2. проверка
        if os.path.getsize(tmp) != total:
            raise PaddingError(f"Проверка не пройдена: размер {os.path.getsize(tmp)} вместо {total} байт.")
        sha2 = hashlib.sha256()
        with open(tmp, "rb") as fv:
            pos = 0
            while pos < total:
                check_cancel()
                want = (orig - pos) if pos < orig else (total - pos)
                chunk = fv.read(min(BUF, want))
                if not chunk:
                    raise PaddingError("Проверка не пройдена: неожиданный конец файла.")
                if pos < orig:
                    sha2.update(chunk)
                elif chunk != _ZEROS[:len(chunk)]:
                    raise PaddingError("Проверка не пройдена: добавленная область содержит лишние данные.")
                pos += len(chunk)
                done += len(chunk)
                report(done / work)
        if sha2.digest() != src_hash:
            raise PaddingError("Проверка не пройдена: исходная часть файла отличается от оригинала.")

        # 3. публикация
        os.replace(tmp, dst)
        moved = True
        if os.path.getsize(dst) != total:
            raise PaddingError("Проверка не пройдена: итоговый размер не совпал.")
        report(1.0)
        return Result(os.path.abspath(dst), orig, add, total)

    except PermissionError:
        raise PaddingError("Нет доступа для записи в выбранную папку. Выберите другое место сохранения.")
    except OSError as e:
        if e.errno == errno.ENOSPC:
            raise PaddingError("Недостаточно места на диске для сохранения результата.")
        raise PaddingError(f"Ошибка ввода-вывода: {e}")
    finally:
        if not moved:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
