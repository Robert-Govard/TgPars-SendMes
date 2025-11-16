"""
Скрипт для рассылки сообщений в Telegram по username из Excel файла
"""

import asyncio
import os
from datetime import datetime
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import UsernameNotOccupiedError, FloodWaitError, UserPrivacyRestrictedError
import pandas as pd

# Загружаем переменные окружения
load_dotenv()

# Получаем данные из .env
API_ID = os.getenv('API_ID')
API_HASH = os.getenv('API_HASH')
PHONE = os.getenv('PHONE', '')

# Инициализация клиента
client = TelegramClient('session', API_ID, API_HASH)

# Текст сообщения для рассылки (можно изменить)
MESSAGE_TEXT = """
Привет! ✋
Мы с командой создали Telegram-бота, который сохраняет удалённые и изменённые сообщения, а также может сохранять одноразовые кружки. Сейчас мы ищем тестировщиков и хотим предложить тебе бесплатно попробовать нашего бота!

Если интересно — присоединяйся 👉 @AmenderLogBot

Будем рады твоему фидбеку! 💬✨
"""

# Файл с пользователями
EXCEL_FILE = 'premium_users_20251116_180710.xlsx'

# Задержка между сообщениями (в секундах) для избежания флуд-лимитов
DELAY_BETWEEN_MESSAGES = 2

# Максимальное время ожидания при FloodWait (в секундах)
# Если FloodWait больше этого значения, отправка будет пропущена
MAX_FLOODWAIT_SECONDS = 3600  # 1 час


async def send_message_to_user(username, message_text):
    """
    Отправляет сообщение пользователю по username с обработкой FloodWait
    
    Args:
        username: Username пользователя (с @ или без)
        message_text: Текст сообщения для отправки
    
    Returns:
        tuple: (success: bool, error_message: str or None, flood_wait_seconds: int)
              flood_wait_seconds > 0 означает, что нужно подождать перед повторной попыткой
    """
    # Убираем @ если есть
    username = username.strip()
    if username.startswith('@'):
        username = username[1:]
    
    # Пропускаем пустые или некорректные username
    if not username or username == 'Нет username' or username == 'nan':
        return False, "Пустой или некорректный username", 0
    
    try:
        # Получаем entity пользователя
        entity = await client.get_entity(username)
        
        # Отправляем сообщение
        await client.send_message(entity, message_text)
        
        return True, None, 0
        
    except UsernameNotOccupiedError:
        return False, "Username не существует", 0
    except UserPrivacyRestrictedError:
        return False, "Пользователь ограничил получение сообщений", 0
    except FloodWaitError as e:
        wait_seconds = e.seconds
        
        # Если FloodWait слишком большой, пропускаем
        if wait_seconds > MAX_FLOODWAIT_SECONDS:
            return False, f"FloodWait слишком большой: {wait_seconds} секунд (максимум {MAX_FLOODWAIT_SECONDS})", wait_seconds
        
        # Возвращаем информацию о необходимости ожидания
        # Добавляем небольшую дополнительную задержку для безопасности
        total_wait = wait_seconds + 1
        return False, f"FloodWait: ожидание {total_wait} секунд...", total_wait
    except Exception as e:
        return False, f"Ошибка: {str(e)}", 0


async def main():
    """Основная функция рассылки"""
    # Проверяем наличие файла
    if not os.path.exists(EXCEL_FILE):
        print(f"Ошибка: файл {EXCEL_FILE} не найден!")
        return
    
    # Загружаем Excel файл
    print(f"Загружаю данные из {EXCEL_FILE}...")
    try:
        df = pd.read_excel(EXCEL_FILE)
    except Exception as e:
        print(f"Ошибка при чтении файла: {e}")
        return
    
    # Проверяем наличие колонки username
    if 'username' not in df.columns:
        print("Ошибка: в файле нет колонки 'username'!")
        print(f"Доступные колонки: {df.columns.tolist()}")
        return
    
    # Подключаемся к Telegram
    await client.start(phone=PHONE if PHONE else None)
    print("Подключено к Telegram")
    print("=" * 50)
    
    # Проверяем текст сообщения
    if not MESSAGE_TEXT or MESSAGE_TEXT.strip() == "":
        print("ВНИМАНИЕ: Текст сообщения не задан!")
        print("Пожалуйста, отредактируйте переменную MESSAGE_TEXT в скрипте.")
        response = input("Продолжить с пустым сообщением? (yes/no): ")
        if response.lower() != 'yes':
            await client.disconnect()
            return
    
    # Получаем список username
    usernames = df['username'].dropna().unique().tolist()
    
    # Фильтруем валидные username
    valid_usernames = []
    for username in usernames:
        username_str = str(username).strip()
        if username_str and username_str != 'Нет username' and username_str != 'nan':
            # Убираем @ если есть
            if username_str.startswith('@'):
                username_str = username_str[1:]
            valid_usernames.append(username_str)
    
    total_users = len(valid_usernames)
    print(f"Найдено уникальных username: {total_users}")
    print(f"Текст сообщения: {MESSAGE_TEXT[:50]}..." if len(MESSAGE_TEXT) > 50 else f"Текст сообщения: {MESSAGE_TEXT}")
    print("=" * 50)
    
    # Подтверждение
    print(f"\nВы собираетесь отправить сообщение {total_users} пользователям.")
    confirm = input("Продолжить? (yes/no): ")
    if confirm.lower() != 'yes':
        print("Отменено пользователем.")
        await client.disconnect()
        return
    
    # Статистика
    successful = 0
    failed = 0
    failed_users = []
    
    # Отправляем сообщения
    print("\nНачинаю рассылку...")
    print("=" * 50)
    
    for i, username in enumerate(valid_usernames, 1):
        print(f"[{i}/{total_users}] Отправка @{username}...", end=" ", flush=True)
        
        success, error, flood_wait = await send_message_to_user(username, MESSAGE_TEXT)
        
        if success:
            print("✓ Успешно")
            successful += 1
        else:
            # Если это FloodWait, который можно обработать автоматически
            if flood_wait > 0 and flood_wait <= MAX_FLOODWAIT_SECONDS:
                print(f"\n⚠ FloodWait: ожидание {flood_wait} секунд...", end=" ", flush=True)
                
                # Показываем прогресс ожидания
                for remaining in range(flood_wait, 0, -10):
                    if remaining > 10:
                        print(f"{remaining}с...", end=" ", flush=True)
                        await asyncio.sleep(10)
                    else:
                        print(f"{remaining}с...", end=" ", flush=True)
                        await asyncio.sleep(remaining)
                
                print("\nПовторная попытка отправки...", end=" ", flush=True)
                
                # Повторная попытка после ожидания
                success, error, _ = await send_message_to_user(username, MESSAGE_TEXT)
                
                if success:
                    print("✓ Успешно (после ожидания)")
                    successful += 1
                else:
                    print(f"✗ Ошибка: {error}")
                    failed += 1
                    failed_users.append((username, error))
            else:
                print(f"✗ Ошибка: {error}")
                failed += 1
                failed_users.append((username, error))
        
        # Задержка между сообщениями (кроме последнего)
        if i < total_users:
            await asyncio.sleep(DELAY_BETWEEN_MESSAGES)
    
    # Выводим статистику
    print("=" * 50)
    print("\nРассылка завершена!")
    print(f"Успешно отправлено: {successful}")
    print(f"Ошибок: {failed}")
    
    # Сохраняем отчет об ошибках
    if failed_users:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        report_file = f'failed_messages_{timestamp}.txt'
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("Отчет об ошибках рассылки\n")
            f.write("=" * 50 + "\n")
            f.write(f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Всего ошибок: {failed}\n\n")
            for username, error in failed_users:
                f.write(f"@{username}: {error}\n")
        print(f"\nОтчет об ошибках сохранен в {report_file}")
    
    await client.disconnect()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\nРассылка прервана пользователем.")
    except Exception as e:
        print(f"\nКритическая ошибка: {e}")
        import traceback
        traceback.print_exc()

