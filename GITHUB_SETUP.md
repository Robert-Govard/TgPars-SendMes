# Инструкция по созданию репозитория на GitHub

## Шаг 1: Создайте репозиторий на GitHub

1. Перейдите на https://github.com/new
2. Название репозитория: `TgParsAndMes`
3. Описание (опционально): "Telegram Premium Parser and Message Sender"
4. Выберите **Public** или **Private**
5. **НЕ** добавляйте README, .gitignore или лицензию (они уже есть)
6. Нажмите **Create repository**

## Шаг 2: Подключите локальный репозиторий к GitHub

После создания репозитория выполните следующие команды:

```bash
cd d:\project\TgParser
git remote add origin https://github.com/ВАШ_USERNAME/TgParsAndMes.git
git branch -M main
git push -u origin main
```

**Замените `ВАШ_USERNAME` на ваш GitHub username!**

## Альтернативный способ (через SSH)

Если вы используете SSH ключи:

```bash
git remote add origin git@github.com:ВАШ_USERNAME/TgParsAndMes.git
git branch -M main
git push -u origin main
```

## Проверка

После выполнения команд проверьте, что все файлы загружены:
- Откройте https://github.com/ВАШ_USERNAME/TgParsAndMes
- Убедитесь, что все файлы присутствуют

