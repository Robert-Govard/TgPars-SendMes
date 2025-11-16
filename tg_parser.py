"""
Telegram Parser для сбора пользователей с Telegram Premium
из групп и чатов, в которых вы состоите
"""

import asyncio
import csv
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


async def get_premium_users_from_dialog(dialog):
    """Получает список пользователей с Premium из диалога"""
    premium_users = []
    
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
            
            # Фильтруем пользователей с Premium
            for user in participants:
                if hasattr(user, 'premium') and user.premium:
                    premium_users.append({
                        'user_id': user.id,
                        'username': f'@{user.username}' or 'Нет username',
                        'first_name': user.first_name or '',
                        'last_name': user.last_name or '',
                        'phone': user.phone or 'Скрыт',
                        'group_name': dialog.name,
                        'group_id': dialog.id,
                        'is_bot': user.bot,
                        'is_verified': user.verified if hasattr(user, 'verified') else False,
                    })
            
            print(f"  Найдено пользователей с Premium: {len(premium_users)}")
            
    except Exception as e:
        print(f"Ошибка при обработке {dialog.name}: {str(e)}")
    
    return premium_users


async def main():
    """Основная функция парсера"""
    await client.start(phone=PHONE if PHONE else None)
    
    print("Начинаю парсинг...")
    print("=" * 50)
    
    all_premium_users = []
    
    # Получаем все диалоги (группы и чаты)
    async for dialog in client.iter_dialogs():
        # Пропускаем личные чаты, обрабатываем только группы и каналы
        if dialog.is_group or dialog.is_channel:
            premium_users = await get_premium_users_from_dialog(dialog)
            all_premium_users.extend(premium_users)
            
            # Небольшая задержка, чтобы не перегружать API
            await asyncio.sleep(1)
    
    print("=" * 50)
    print(f"Всего найдено пользователей с Premium: {len(all_premium_users)}")
    
    if all_premium_users:
        # Создаем DataFrame и сохраняем в CSV
        df = pd.DataFrame(all_premium_users)
        
        # Явно указываем порядок столбцов для гарантии правильной структуры
        column_order = ['user_id', 'username', 'first_name', 'last_name', 'phone', 
                       'group_name', 'group_id', 'is_bot', 'is_verified']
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
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f'premium_users_{timestamp}.xlsx'
        
        # Сохраняем в Excel с автошириной столбцов
        with pd.ExcelWriter(filename, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Premium Users')
            
            # Настраиваем ширину столбцов
            worksheet = writer.sheets['Premium Users']
            from openpyxl.utils import get_column_letter
            
            for idx, col in enumerate(df.columns, 1):
                max_length = max(
                    df[col].astype(str).map(len).max(),
                    len(str(col))
                )
                column_letter = get_column_letter(idx)
                worksheet.column_dimensions[column_letter].width = min(max_length + 2, 50)
        
        print(f"\nРезультаты сохранены в файл: {filename}")
        print(f"Уникальных пользователей с Premium: {len(df)}")
        
        # Выводим статистику
        print("\nСтатистика:")
        print(f"  Всего групп обработано: {df['group_name'].nunique()}")
        print(f"  Пользователей с Premium: {len(df)}")
        print(f"  Из них ботов: {df['is_bot'].sum()}")
        print(f"  Из них верифицированных: {df['is_verified'].sum()}")
        
        # Топ групп по количеству Premium пользователей
        print("\nТоп групп по количеству Premium пользователей:")
        top_groups = df['group_name'].value_counts().head(10)
        for group, count in top_groups.items():
            print(f"  {group}: {count}")
    else:
        print("Пользователей с Premium не найдено.")
    
    await client.disconnect()


if __name__ == '__main__':
    asyncio.run(main())

