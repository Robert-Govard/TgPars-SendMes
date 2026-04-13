"""
Скрипт для добавления пользователей в Telegram-канал по данным из Excel файла
"""

import asyncio
import json
import os
import random
from datetime import datetime
from decimal import Decimal, InvalidOperation
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import (
    UsernameNotOccupiedError,
    FloodWaitError,
    UserPrivacyRestrictedError,
    ChatAdminRequiredError,
    UserAlreadyParticipantError,
)
from telethon.errors.rpcerrorlist import (
    PeerIdInvalidError,
    UserIdInvalidError,
    UserInvalidError,
    UserNotMutualContactError,
    UserNotParticipantError,
)
from telethon.tl.functions.channels import InviteToChannelRequest, GetParticipantRequest
from telethon.tl.types import Channel, InputPeerChannel, InputPeerUser
import pandas as pd

# Загружаем переменные окружения
load_dotenv()

# Получаем данные из .env
API_ID = os.getenv('API_ID')
API_HASH = os.getenv('API_HASH')
PHONE = os.getenv('PHONE', '')

# Инициализация клиента
client = TelegramClient('session', API_ID, API_HASH)

# Канал/группа, куда добавляем пользователей.
# Можно указать:
# - '@channel_username'
# - 'https://t.me/channel_username'
# - числовой id/peer (если знаете что делаете)
TARGET_CHANNEL = '@UrbanMixCN'

# Файл с пользователями
EXCEL_FILE = 'users_20260413_191804.xlsx'

# Плавающая задержка между инвайтами (в секундах) для избежания лимитов
# Пример: 25..40 секунд
DELAY_BETWEEN_INVITES_MIN = 25
DELAY_BETWEEN_INVITES_MAX = 40

# Проверять ли перед инвайтом, состоит ли уже пользователь в канале/группе.
# Важно: проверка делает дополнительный запрос на каждого пользователя и может замедлять работу.
CHECK_ALREADY_IN_CHANNEL = True

# Если словили "Too many requests", делаем паузу и продолжаем.
TOO_MANY_REQUESTS_SLEEP_SECONDS = 10 * 60  # 10 минут

# Файл состояния, чтобы при перезапуске не инвайтить повторно
INVITER_STATE_FILE = 'inviter_state.json'

# Максимальное время ожидания при FloodWait (в секундах)
# Если FloodWait больше этого значения, инвайт будет пропущен
MAX_FLOODWAIT_SECONDS = 3600  # 1 час


def _normalize_username(value: str) -> str:
    value = str(value).strip()
    if value.startswith('@'):
        value = value[1:]
    return value


def _is_empty_username(value: str) -> bool:
    v = str(value).strip()
    return (not v) or v.lower() == 'nan' or v == 'Нет username'


def _parse_int_lossless(value):
    """
    Парсит int из Excel/CSV без потери точности.
    Excel иногда отдаёт большие числа как float/строку вида '1.234e+18' или '123.0'.
    """
    if value is None:
        raise ValueError("empty")
    if isinstance(value, int):
        return value

    s = str(value).strip()
    if not s or s.lower() == 'nan':
        raise ValueError("empty")

    # Частый кейс: '123.0'
    if s.endswith('.0'):
        s = s[:-2]

    # Научная нотация: '1.234E+18'
    try:
        d = Decimal(s)
        if d != d.to_integral_value():
            raise ValueError("not integer")
        return int(d)
    except (InvalidOperation, ValueError):
        # Фолбэк: обычный int из строки
        return int(s)


def _truthy(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    return s in ('1', 'true', 'yes', 'y', 'да', 'истина')


def _load_inviter_state():
    if not os.path.exists(INVITER_STATE_FILE):
        return {"processed": {}}
    try:
        with open(INVITER_STATE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"processed": {}}
        if not isinstance(data.get("processed"), dict):
            data["processed"] = {}
        return data
    except Exception:
        return {"processed": {}}


def _save_inviter_state(state: dict):
    with open(INVITER_STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _user_key(user_ref) -> str:
    """
    Стабильный ключ для состояния:
    - для dict/tuple: user:<user_id>
    - для username: username:<lower>
    """
    if isinstance(user_ref, dict):
        uid = user_ref.get("user_id")
        return f"user:{uid}"
    if isinstance(user_ref, tuple) and len(user_ref) >= 1:
        return f"user:{user_ref[0]}"
    if isinstance(user_ref, int):
        return f"user:{user_ref}"
    return f"username:{str(user_ref).strip().lower()}"


def _is_too_many_requests_error(err: str) -> bool:
    s = str(err).lower()
    return "too many requests" in s or "flood" in s and "wait" not in s


def _next_invite_delay_seconds() -> float:
    mn = float(DELAY_BETWEEN_INVITES_MIN)
    mx = float(DELAY_BETWEEN_INVITES_MAX)
    if mx < mn:
        mn, mx = mx, mn
    if mx == mn:
        return mn
    return random.uniform(mn, mx)


async def _resolve_target_channel(channel_ref: str):
    channel_ref = str(channel_ref).strip()
    if channel_ref.startswith('https://t.me/'):
        channel_ref = '@' + channel_ref.split('/')[-1]
    entity = await client.get_entity(channel_ref)
    if not isinstance(entity, (Channel, InputPeerChannel)):
        raise ValueError("TARGET_CHANNEL должен быть каналом/группой (Channel)")
    return entity


async def _resolve_user_entity_for_invite(user_ref):
    """
    Возвращает entity пользователя (желательно InputPeerUser),
    плюс username для fallback, если он есть.
    """
    fallback_username = None

    if isinstance(user_ref, dict):
        user_id = user_ref.get('user_id')
        access_hash = user_ref.get('access_hash')
        fallback_username = user_ref.get('username')
    elif isinstance(user_ref, tuple) and len(user_ref) in (2, 3):
        user_id = user_ref[0]
        access_hash = user_ref[1]
        fallback_username = user_ref[2] if len(user_ref) == 3 else None
    else:
        user_id = None
        access_hash = None

    entity = None
    if user_id is not None and access_hash is not None:
        try:
            entity = InputPeerUser(int(user_id), int(access_hash))
        except Exception:
            entity = None

    if entity is None:
        entity = await client.get_entity(user_ref)

    return entity, fallback_username


async def is_user_in_channel(user_ref, channel_entity):
    """
    Проверяет, состоит ли пользователь в канале/группе.
    Возвращает:
      - True/False если смогли проверить
      - None если проверить нельзя (нет прав/ограничения)
    """
    try:
        channel_peer = await client.get_input_entity(channel_entity)
        user_entity, fallback_username = await _resolve_user_entity_for_invite(user_ref)

        try:
            await client(GetParticipantRequest(channel_peer, user_entity))
            return True
        except UserNotParticipantError:
            return False
        except (UserIdInvalidError, UserInvalidError, PeerIdInvalidError):
            if fallback_username and not _is_empty_username(fallback_username):
                ent2 = await client.get_entity(_normalize_username(fallback_username))
                try:
                    await client(GetParticipantRequest(channel_peer, ent2))
                    return True
                except UserNotParticipantError:
                    return False
            return None
    except ChatAdminRequiredError:
        return None
    except Exception:
        return None


async def invite_user_to_channel(user_ref, channel_entity):
    """
    Добавляет пользователя в канал/группу с обработкой FloodWait.

    Args:
        user_ref: user_id или username (без @)
        channel_entity: entity канала/группы

    Returns:
        tuple: (success: bool, error_message: str or None, flood_wait_seconds: int)
              flood_wait_seconds > 0 означает, что нужно подождать перед повторной попыткой
    """
    try:
        entity, fallback_username = await _resolve_user_entity_for_invite(user_ref)

        channel_peer = await client.get_input_entity(channel_entity)
        await client(InviteToChannelRequest(channel_peer, [entity]))
        return True, None, 0
    except UsernameNotOccupiedError:
        return False, "Username не существует", 0
    except UserAlreadyParticipantError:
        return False, "Уже участник", 0
    except UserPrivacyRestrictedError:
        return False, "Пользователь запретил добавление/инвайты (privacy)", 0
    except ChatAdminRequiredError:
        return False, "Нужны права администратора в канале/группе для инвайта", 0
    except UserNotMutualContactError:
        return False, "Нельзя добавить: пользователь не mutual-contact / запретил добавление", 0
    except (UserIdInvalidError, UserInvalidError, PeerIdInvalidError) as e:
        # Часто это означает неверный access_hash (испорчен Excel) или entity не резолвится по id.
        if fallback_username and not _is_empty_username(fallback_username):
            try:
                username = _normalize_username(fallback_username)
                ent2 = await client.get_entity(username)
                channel_peer = await client.get_input_entity(channel_entity)
                await client(InviteToChannelRequest(channel_peer, [ent2]))
                return True, None, 0
            except Exception as e2:
                return False, f"Ошибка: {str(e)}; fallback по username не помог: {str(e2)}", 0
        return False, f"Ошибка: {str(e)}", 0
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
    """Основная функция добавления пользователей в канал/группу"""
    # Проверяем наличие файла
    if not os.path.exists(EXCEL_FILE):
        print(f"Ошибка: файл {EXCEL_FILE} не найден!")
        return
    
    # Загружаем Excel файл
    print(f"Загружаю данные из {EXCEL_FILE}...")
    try:
        # Важно: user_id/access_hash — 64-bit числа, Excel/pandas могут "сломать" их как float.
        # Читаем как object/строки, а затем парсим вручную.
        df = pd.read_excel(
            EXCEL_FILE,
            dtype={
                'user_id': 'object',
                'access_hash': 'object',
                'username': 'object',
            },
        )
    except Exception as e:
        print(f"Ошибка при чтении файла: {e}")
        return
    
    # Подключаемся к Telegram
    await client.start(phone=PHONE if PHONE else None)
    print("Подключено к Telegram")
    print("=" * 50)

    inviter_state = _load_inviter_state()
    processed = inviter_state["processed"]
    if inviter_state.get("target_channel") != TARGET_CHANNEL:
        # Если поменяли канал — начинаем новое состояние
        inviter_state = {
            "target_channel": TARGET_CHANNEL,
            "excel_file": EXCEL_FILE,
            "started_at": datetime.now().strftime('%Y%m%d_%H%M%S'),
            "processed": {},
        }
        processed = inviter_state["processed"]
        _save_inviter_state(inviter_state)

    # Получаем entity целевого канала/группы
    try:
        channel_entity = await _resolve_target_channel(TARGET_CHANNEL)
    except Exception as e:
        print(f"Ошибка: не удалось определить TARGET_CHANNEL ({TARGET_CHANNEL}): {e}")
        await client.disconnect()
        return
    
    # Формируем список пользователей (приоритет):
    # - (user_id, access_hash) если есть оба (самый надёжный для Telethon)
    # - user_id если есть (может не резолвиться у Telethon)
    # - username
    users_to_invite = []
    if 'user_id' in df.columns and 'access_hash' in df.columns:
        # Берём также username, чтобы был fallback
        cols = ['user_id', 'access_hash']
        if 'username' in df.columns:
            cols.append('username')
        if 'is_bot' in df.columns:
            cols.append('is_bot')
        rows = df[cols].dropna(subset=['user_id', 'access_hash']).drop_duplicates().values.tolist()

        for row in rows:
            try:
                user_id_raw = row[0]
                access_hash_raw = row[1]
                username_raw = row[2] if len(row) > 2 else None
                is_bot_raw = row[3] if len(row) > 3 else None

                if _truthy(is_bot_raw):
                    continue

                user_id = _parse_int_lossless(user_id_raw)
                access_hash = _parse_int_lossless(access_hash_raw)
                if user_id <= 0 or access_hash == 0:
                    continue
                users_to_invite.append(
                    {
                        'user_id': user_id,
                        'access_hash': access_hash,
                        'username': username_raw,
                        'is_bot': bool(_truthy(is_bot_raw)),
                    }
                )
            except Exception:
                continue
    elif 'user_id' in df.columns:
        user_ids = df['user_id'].dropna().drop_duplicates().tolist()
        for user_id_raw in user_ids:
            try:
                user_id = _parse_int_lossless(user_id_raw)
                if user_id <= 0:
                    continue
                users_to_invite.append(user_id)
            except Exception:
                continue
    else:
        if 'username' not in df.columns:
            print("Ошибка: в файле нет колонки 'username' (и нет 'user_id/access_hash')!")
            print(f"Доступные колонки: {df.columns.tolist()}")
            await client.disconnect()
            return
        cols = ['username']
        if 'is_bot' in df.columns:
            cols.append('is_bot')
        rows = df[cols].dropna(subset=['username']).drop_duplicates().values.tolist()
        for row in rows:
            username = row[0]
            is_bot_raw = row[1] if len(row) > 1 else None
            if _truthy(is_bot_raw):
                continue
            if _is_empty_username(username):
                continue
            users_to_invite.append(_normalize_username(username))

    total_users = len(users_to_invite)
    print(f"Найдено уникальных пользователей для добавления: {total_users}")
    print(f"Цель: {TARGET_CHANNEL}")
    print("=" * 50)
    
    # Подтверждение
    print(f"\nВы собираетесь добавить {total_users} пользователей в канал/группу.")
    confirm = input("Продолжить? (yes/no): ")
    if confirm.lower() != 'yes':
        print("Отменено пользователем.")
        await client.disconnect()
        return
    
    # Статистика
    successful = 0
    failed = 0
    failed_users = []
    
    # Добавляем пользователей
    print("\nНачинаю добавление...")
    print("=" * 50)
    
    for i, user_ref in enumerate(users_to_invite, 1):
        key = _user_key(user_ref)
        if key in processed:
            prev = processed[key]
            prev_status = prev.get("status", "processed") if isinstance(prev, dict) else "processed"
            # Повторно не трогаем только тех, кто точно уже в канале или уже успешно добавлен.
            if prev_status in ("invited", "already_in_channel"):
                print(f"[{i}/{total_users}] Пропуск (уже обработан ранее: {prev_status})")
                continue

        if isinstance(user_ref, dict):
            label = str(user_ref.get('user_id'))
        else:
            label = f"@{user_ref}" if isinstance(user_ref, str) else str(user_ref)
        print(f"[{i}/{total_users}] Инвайт {label}...", end=" ", flush=True)

        if CHECK_ALREADY_IN_CHANNEL:
            in_channel = await is_user_in_channel(user_ref, channel_entity)
            if in_channel is True:
                print("↷ Уже в канале/группе (пропуск)")
                processed[key] = {
                    "status": "already_in_channel",
                    "label": label,
                    "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                }
                _save_inviter_state(inviter_state)
                continue

        success, error, flood_wait = await invite_user_to_channel(user_ref, channel_entity)
        
        if success:
            print("✓ Успешно")
            successful += 1
            processed[key] = {
                "status": "invited",
                "label": label,
                "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            }
            _save_inviter_state(inviter_state)
        else:
            # Если это "слишком много запросов" — делаем паузу и не помечаем как failed навсегда
            if _is_too_many_requests_error(error):
                print(f"⏳ Too many requests: пауза {TOO_MANY_REQUESTS_SLEEP_SECONDS} секунд")
                processed[key] = {
                    "status": "rate_limited",
                    "label": label,
                    "error": error,
                    "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                }
                _save_inviter_state(inviter_state)
                await asyncio.sleep(TOO_MANY_REQUESTS_SLEEP_SECONDS)
                continue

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
                
                print("\nПовторная попытка инвайта...", end=" ", flush=True)
                
                # Повторная попытка после ожидания
                success, error, _ = await invite_user_to_channel(user_ref, channel_entity)
                
                if success:
                    print("✓ Успешно (после ожидания)")
                    successful += 1
                    processed[key] = {
                        "status": "invited",
                        "label": label,
                        "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    }
                    _save_inviter_state(inviter_state)
                else:
                    print(f"✗ Ошибка: {error}")
                    failed += 1
                    failed_users.append((label, error))
                    processed[key] = {
                        "status": "failed",
                        "label": label,
                        "error": error,
                        "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    }
                    _save_inviter_state(inviter_state)
            else:
                print(f"✗ Ошибка: {error}")
                failed += 1
                failed_users.append((label, error))
                processed[key] = {
                    "status": "failed",
                    "label": label,
                    "error": error,
                    "ts": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                }
                _save_inviter_state(inviter_state)
        
        # Плавающая задержка между инвайтами (кроме последнего)
        if i < total_users:
            await asyncio.sleep(_next_invite_delay_seconds())
    
    # Выводим статистику
    print("=" * 50)
    print("\nДобавление завершено!")
    print(f"Успешно добавлено: {successful}")
    print(f"Ошибок: {failed}")
    
    # Сохраняем отчет об ошибках
    if failed_users:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        report_file = f'failed_invites_{timestamp}.txt'
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("Отчет об ошибках добавления в канал/группу\n")
            f.write("=" * 50 + "\n")
            f.write(f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Всего ошибок: {failed}\n\n")
            for user_label, error in failed_users:
                f.write(f"{user_label}: {error}\n")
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

