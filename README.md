# SizeForge (Python)

Создаёт копию EXE-файла, увеличенную **ровно** на заданное число байт / KB / MB. Данные (нули) дописываются
в конец копии; код, PE-структура и ресурсы не затрагиваются. Оригинал только читается и никогда не перезаписывается.

## Запуск из исходников
    pip install -r requirements.txt
    python sizeforge.py

## Сборка в EXE (Windows)
Установите Python 3.9+ с python.org (при установке включите "Add python.exe to PATH"), затем просто запустите:

    build.bat

Результат: `dist\SizeForge.exe` (один файл, Python на другом ПК не нужен).

Вручную:

    pip install pyinstaller tkinterdnd2
    pyinstaller --noconfirm --onefile --windowed --name SizeForge --icon assets\SizeForge.ico --add-data "assets;assets" --collect-all tkinterdnd2 sizeforge.py

## Тесты
    python -m unittest test_core -v

## Файлы
- `sizeforge.py` - интерфейс (tkinter), история, темы, уведомления
- `core.py` - разбор размера, чтение PE, добавление данных и проверка результата
- `test_core.py` - тесты ядра
- `assets/` - иконка и логотип
- Данные пользователя: `%APPDATA%\SizeForge\` (history.json, settings.json)

## Как работает
1. Копирование блоками по 1 MB во временный `*.sizeforge.part`, параллельно SHA-256 исходных данных.
2. Дописывание ровно N нулевых байт.
3. Проверка: длина файла, SHA-256 исходной части, хвост состоит только из нулей.
4. Только после успеха временный файл переименовывается в итоговый; при ошибке/отмене удаляется.

1 KB = 1024 байта, 1 MB = 1 048 576 байт. Дробные значения округляются до байта; точное число показано под полем ввода.
Любое изменение EXE нарушает его цифровую подпись - программа предупреждает об этом.
