"""
Telegram Parser для сбора пользователей с Telegram Premium
из групп и чатов, в которых вы состоите
"""

import asyncio
import csv
import json
import os
from datetime import datetime
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.tl.types import User, Channel, Chat
import pandas as pd

# Загружаем переменные окружения
load_dotenv()

# Получаем данные из .env
API_ID = os.getenv('API_ID')
API_HASH = os.getenv('API_HASH')
PHONE = os.getenv('PHONE', '')

# Инициализация клиента
client = TelegramClient('session', API_ID, API_HASH)

STATE_FILE = 'parser_state.json'
PROGRESS_CSV = 'users_progress.csv'
SHEET_NAME = 'Users'


def _load_state():
    if not os.path.exists(STATE_FILE):
        return None
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _save_state(state: dict):
    with open(STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _append_rows_to_csv(rows: list[dict]):
    if not rows:
        return

    fieldnames = [
        'user_id',
        'access_hash',
        'username',
        'first_name',
        'last_name',
        'phone',
        'group_name',
        'group_id',
        'is_bot',
        'is_verified',
        'is_premium',
    ]
    file_exists = os.path.exists(PROGRESS_CSV)
    with open(PROGRESS_CSV, 'a', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, '') for k in fieldnames})


async def get_users_from_dialog(dialog):
    """Получает список всех пользователей из диалога"""
    users = []
    
    try:
        entity = dialog.entity
        
        # Проверяем, что это группа или канал
        if isinstance(entity, (Channel, Chat)):
            print(f"Обрабатываю: {dialog.name} ({dialog.id})")
            
            # Получаем участников
            participants = []
            async for user in client.iter_participants(entity):
                if isinstance(user, User):
                    participants.append(user)
            
            for user in participants:
                is_premium = bool(getattr(user, 'premium', False))
                users.append({
                    'user_id': user.id,
                    'access_hash': getattr(user, 'access_hash', None),
                    'username': f"@{user.username}" if user.username else 'Нет username',
                    'first_name': user.first_name or '',
                    'last_name': user.last_name or '',
                    'phone': user.phone or 'Скрыт',
                    'group_name': dialog.name,
                    'group_id': dialog.id,
                    'is_bot': user.bot,
                    'is_verified': user.verified if hasattr(user, 'verified') else False,
                    'is_premium': is_premium,
                })
            
            premium_count = sum(1 for u in users if u.get('group_id') == dialog.id and u.get('is_premium'))
            print(f"  Найдено пользователей: {len(participants)} (Premium: {premium_count})")
            
    except Exception as e:
        print(f"Ошибка при обработке {dialog.name}: {str(e)}")
    
    return users


async def main():
    """Основная функция парсера"""
    await client.start(phone=PHONE if PHONE else None)
    
    print("Начинаю парсинг...")
    print("=" * 50)
    
    state = _load_state() or {}
    if not state.get('started_at'):
        state['started_at'] = datetime.now().strftime('%Y%m%d_%H%M%S')
    if not isinstance(state.get('processed_dialog_ids'), list):
        state['processed_dialog_ids'] = []
    processed_dialog_ids = set(state['processed_dialog_ids'])

    # Сохраняем/обновляем состояние сразу, чтобы при падении оно было
    _save_state(state)
    
    # Получаем все диалоги (группы и чаты)
    async for dialog in client.iter_dialogs():
        # Пропускаем личные чаты, обрабатываем только группы и каналы
        if dialog.is_group or dialog.is_channel:
            if dialog.id in processed_dialog_ids:
                continue

            users = await get_users_from_dialog(dialog)
            _append_rows_to_csv(users)

            processed_dialog_ids.add(dialog.id)
            state['processed_dialog_ids'] = list(processed_dialog_ids)
            state['last_dialog_id'] = dialog.id
            state['last_dialog_name'] = dialog.name
            _save_state(state)
            
            # Небольшая задержка, чтобы не перегружать API
            await asyncio.sleep(1)
    
    print("=" * 50)

    if os.path.exists(PROGRESS_CSV):
        print(f"Прогресс сохранён в: {PROGRESS_CSV}")

        df = pd.read_csv(PROGRESS_CSV)
        print(f"Всего строк в прогрессе (с дублями): {len(df)}")
        
        # Явно указываем порядок столбцов для гарантии правильной структуры
        column_order = ['user_id', 'username', 'first_name', 'last_name', 'phone', 
                       'group_name', 'group_id', 'is_bot', 'is_verified', 'is_premium']
        if 'access_hash' in df.columns:
            column_order.insert(1, 'access_hash')
        df = df[column_order]
        
        # Удаляем дубликаты по user_id
        df = df.drop_duplicates(subset=['user_id'])
        
        # Сортируем по имени группы
        df = df.sort_values('group_name')
        
        # Очищаем значения от переносов строк для корректного отображения
        for col in df.columns:
            if df[col].dtype == 'object':  # Только для текстовых столбцов
                df[col] = df[col].astype(str).str.replace('\n', ' ', regex=False)
                df[col] = df[col].str.replace('\r', ' ', regex=False)
                df[col] = df[col].str.replace('\t', ' ', regex=False)
        
        # Сохраняем в Excel формат для гарантированной читаемости
        filename = f"users_{state['started_at']}.xlsx"
        
        # Сохраняем в Excel с автошириной столбцов
        with pd.ExcelWriter(filename, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name=SHEET_NAME)
            
            # Настраиваем ширину столбцов
            worksheet = writer.sheets[SHEET_NAME]
            from openpyxl.utils import get_column_letter
            
            for idx, col in enumerate(df.columns, 1):
                max_length = max(
                    df[col].astype(str).map(len).max(),
                    len(str(col))
                )
                column_letter = get_column_letter(idx)
                worksheet.column_dimensions[column_letter].width = min(max_length + 2, 50)
        
        print(f"\nРезультаты сохранены в файл: {filename}")
        print(f"Уникальных пользователей: {len(df)}")
        try:
            print(f"Из них Premium: {int(df['is_premium'].sum())}")
        except Exception:
            pass
        
        # Выводим статистику
        print("\nСтатистика:")
        print(f"  Всего групп обработано: {df['group_name'].nunique()}")
        print(f"  Пользователей всего: {len(df)}")
        try:
            print(f"  Пользователей Premium: {int(df['is_premium'].sum())}")
        except Exception:
            pass
        print(f"  Из них ботов: {df['is_bot'].sum()}")
        print(f"  Из них верифицированных: {df['is_verified'].sum()}")
        
        # Топ групп по количеству Premium пользователей
        print("\nТоп групп по количеству Premium пользователей:")
        top_groups = df['group_name'].value_counts().head(10)
        for group, count in top_groups.items():
            print(f"  {group}: {count}")
    else:
        print("Пользователей не найдено.")

    state['completed_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _save_state(state)
    
    await client.disconnect()


if __name__ == '__main__':
    asyncio.run(main())

