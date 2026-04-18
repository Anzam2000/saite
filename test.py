import subprocess
import socket
import winreg

print("=== ТЕСТ ПОЛУЧЕНИЯ СЕРИЙНОГО НОМЕРА ===\n")

# 1. Реестр
print("1. Чтение из реестра:")
try:
    key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS")
    serial, _ = winreg.QueryValueEx(key, "SystemSerialNumber")
    winreg.CloseKey(key)
    print(f"   Результат: '{serial}'")
except Exception as e:
    print(f"   Ошибка: {e}")

# 2. WMIC
print("\n2. WMIC:")
try:
    result = subprocess.run(['wmic', 'bios', 'get', 'serialnumber'],
                          capture_output=True, timeout=5)
    output = result.stdout.decode('cp866', errors='ignore')
    lines = output.strip().split('\n')
    if len(lines) >= 2:
        print(f"   Результат: '{lines[1].strip()}'")
except Exception as e:
    print(f"   Ошибка: {e}")

# 3. WMIC с CSV форматом
print("\n3. WMIC CSV:")
try:
    result = subprocess.run(['wmic', 'bios', 'get', 'serialnumber', '/format:csv'],
                          capture_output=True, timeout=5)
    output = result.stdout.decode('utf-8', errors='ignore')
    lines = output.strip().split('\n')
    if len(lines) >= 2:
        parts = lines[1].split(',')
        if len(parts) >= 2:
            print(f"   Результат: '{parts[1].strip()}'")
except Exception as e:
    print(f"   Ошибка: {e}")

# 4. PowerShell
print("\n4. PowerShell:")
try:
    result = subprocess.run(
        ['powershell', '-Command', 'Get-WmiObject win32_bios | Select-Object -ExpandProperty SerialNumber'],
        capture_output=True, timeout=5
    )
    output = result.stdout.decode('utf-8', errors='ignore')
    print(f"   Результат: '{output.strip()}'")
except Exception as e:
    print(f"   Ошибка: {e}")

# 5. Имя компьютера
print(f"\n5. Имя компьютера: {socket.gethostname()}")