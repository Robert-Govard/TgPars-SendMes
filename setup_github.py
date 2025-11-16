"""
Скрипт для автоматического создания репозитория на GitHub и загрузки кода
Требуется: pip install PyGithub
"""

import os
import subprocess
import sys

def create_github_repo():
    """Создает репозиторий на GitHub и загружает код"""
    
    try:
        from github import Github
    except ImportError:
        print("Установите PyGithub: pip install PyGithub")
        return False
    
    # Получаем токен из переменной окружения или запрашиваем
    token = os.getenv('GITHUB_TOKEN')
    if not token:
        token = input("Введите ваш GitHub Personal Access Token: ").strip()
        if not token:
            print("Токен не указан. Создайте токен на https://github.com/settings/tokens")
            return False
    
    try:
        # Подключаемся к GitHub
        g = Github(token)
        user = g.get_user()
        
        # Создаем репозиторий
        repo_name = "TgParsAndMes"
        print(f"Создаю репозиторий {repo_name}...")
        
        try:
            repo = user.create_repo(
                repo_name,
                description="Telegram Premium Parser and Message Sender",
                private=False,
                auto_init=False
            )
            print(f"✓ Репозиторий создан: {repo.html_url}")
        except Exception as e:
            if "already exists" in str(e).lower():
                print(f"Репозиторий {repo_name} уже существует")
                repo = user.get_repo(repo_name)
            else:
                raise
        
        # Добавляем remote и пушим
        print("\nДобавляю remote...")
        try:
            subprocess.run(["git", "remote", "remove", "origin"], 
                         capture_output=True, check=False)
        except:
            pass
        
        username = user.login
        repo_url = f"https://github.com/{username}/{repo_name}.git"
        
        subprocess.run(["git", "remote", "add", "origin", repo_url], check=True)
        print(f"✓ Remote добавлен: {repo_url}")
        
        # Переименовываем ветку в main если нужно
        subprocess.run(["git", "branch", "-M", "main"], check=True)
        
        # Пушим код
        print("\nЗагружаю код на GitHub...")
        subprocess.run(["git", "push", "-u", "origin", "main"], check=True)
        print(f"\n✓ Код успешно загружен!")
        print(f"✓ Репозиторий: {repo.html_url}")
        
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"Ошибка при выполнении git команды: {e}")
        return False
    except Exception as e:
        print(f"Ошибка: {e}")
        return False

if __name__ == '__main__':
    print("=" * 50)
    print("Создание репозитория на GitHub")
    print("=" * 50)
    
    if create_github_repo():
        print("\n✓ Готово!")
    else:
        print("\n✗ Не удалось создать репозиторий")
        print("\nИспользуйте инструкции из GITHUB_SETUP.md для ручного создания")

