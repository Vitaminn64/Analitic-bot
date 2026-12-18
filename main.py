
import os
import json
import asyncio
from datetime import datetime, timezone, timedelta
from threading import Thread
from flask import Flask
import discord
from discord.ext import commands, tasks

# --- НАСТРОЙКИ ---
TZ_OFFSET = timezone(timedelta(hours=4))  # Саратов (UTC+4)
REPORT_DAY = 6                          # 6 = Воскресенье (0 - Пн, ..., 6 - Вс)
REPORT_HOUR = 12                        # 12:00
REPORT_MINUTE = 0

WAVE_LINE = "≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈≈"

IGNORED_ACTIVITIES = ["Custom Status", "Spotify", "Hang Status"]

# --- МИНИ-СЕРВЕР ДЛЯ RENDER И CRON-JOB ---
app = Flask('')

@app.route('/')
def home():
    return "Stats Bot is alive!"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_web)
    t.start()

# --- НАСТРОЙКА БОТА ---
intents = discord.Intents.default()
intents.members = True
intents.presences = True
intents.voice_states = True
intents.guilds = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

stats_data = {
    "voice_minutes": {},
    "game_minutes": {},
    "last_winner_id": None,
    "last_report_date": ""
}
db_message = None

def format_time(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    if hours > 0:
        return f"{hours} ч. {mins} мин."
    return f"{mins} мин."

async def load_stats():
    global stats_data, db_message
    db_channel_id = int(os.environ.get("DB_CHANNEL_ID", 0))
    channel = bot.get_channel(db_channel_id)
    if not channel:
        print("ВНИМАНИЕ: DB_CHANNEL_ID не найден!")
        return

    async for msg in channel.history(limit=100):
        if msg.author == bot.user and msg.content.startswith("```json"):
            db_message = msg
            try:
                raw_json = msg.content.replace("```json\n", "").replace("\n```", "")
                loaded = json.loads(raw_json)
                stats_data.update(loaded)
                print("Статистика успешно загружена из канала-базы!")
            except Exception as e:
                print(f"Ошибка чтения JSON: {e}")
            break

    if not db_message:
        db_message = await channel.send(f"```json\n{json.dumps(stats_data, ensure_ascii=False)}\n```")

async def save_stats():
    global db_message
    if db_message:
        try:
            content = f"```json\n{json.dumps(stats_data, ensure_ascii=False)}\n```"
            await db_message.edit(content=content)
        except Exception as e:
            print(f"Ошибка сохранения статистики: {e}")

@tasks.loop(minutes=1)
async def track_activity():
    guild_id = int(os.environ.get("GUILD_ID", 0))
    guild = bot.get_guild(guild_id)
    if not guild:
        return

    updated = False
    for vc in guild.voice_channels:
        for member in vc.members:
            if member.bot or member.voice.self_deaf or member.voice.deaf:
                continue

            uid = str(member.id)
            stats_data["voice_minutes"][uid] = stats_data["voice_minutes"].get(uid, 0) + 1
            updated = True

            for activity in member.activities:
                if activity.type == discord.ActivityType.playing and activity.name not in IGNORED_ACTIVITIES:
                    game_name = activity.name
                    stats_data["game_minutes"][game_name] = stats_data["game_minutes"].get(game_name, 0) + 1
                    break

    now = datetime.now(TZ_OFFSET)
    if updated and now.minute % 5 == 0:
        await save_stats()

@tasks.loop(seconds=30)
async def weekly_report_check():
    now = datetime.now(TZ_OFFSET)
    today_str = now.strftime("%Y-%m-%d")

    if (
        now.weekday() == REPORT_DAY
        and now.hour == REPORT_HOUR
        and now.minute == REPORT_MINUTE
        and stats_data.get("last_report_date") != today_str
    ):
        stats_data["last_report_date"] = today_str
        await send_weekly_report()

async def send_weekly_report():
    guild_id = int(os.environ.get("GUILD_ID", 0))
    announce_id = int(os.environ.get("ANNOUNCE_CHANNEL_ID", 0))
    role_id = int(os.environ.get("WINNER_ROLE_ID", 0))

    guild = bot.get_guild(guild_id)
    announce_channel = bot.get_channel(announce_id)
    winner_role = guild.get_role(role_id) if guild else None

    if not guild or not announce_channel:
        print("Ошибка: не найден сервер или канал объявлений!")
        return

    voice_dict = stats_data.get("voice_minutes", {})
    sorted_users = sorted(voice_dict.items(), key=lambda x: x[1], reverse=True)

    game_dict = stats_data.get("game_minutes", {})
    top_game_text = "На этой неделе в войсе общались без запуска игр."
    if game_dict:
        top_game, game_mins = max(game_dict.items(), key=lambda x: x[1])
        top_game_text = f"**{top_game}** ({format_time(game_mins)})"

    if winner_role:
        for member in winner_role.members:
            try:
                await member.remove_roles(winner_role, reason="Итоги новой недели")
            except discord.Forbidden:
                pass

    if not sorted_users:
        msg_text = (
            f"{WAVE_LINE}\n\n"
            f"@everyone\n\n"
            f"📊 **Еженедельная сводка Штаб-квартиры**\n\n"
            f"На этой неделе голосовые каналы пустовали — рекордсменов нет. Самое время залетать в войс на новой неделе!"
        )
        await announce_channel.send(msg_text)
    else:
        top_uid, top_mins = sorted_users[0]
        winner_member = guild.get_member(int(top_uid))

        if winner_member and winner_role:
            try:
                await winner_member.add_roles(winner_role, reason="Самый активный участник недели")
            except discord.Forbidden:
                print("Нет прав на выдачу роли победителя!")

        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        leaderboard_lines = []
        for idx, (uid, mins) in enumerate(sorted_users[:5]):
            member = guild.get_member(int(uid))
            name = member.mention if member else f"<@{uid}>"
            leaderboard_lines.append(f"{medals[idx]} {name} — **{format_time(mins)}**")

        leaderboard_str = "\n".join(leaderboard_lines)
        winner_mention = winner_member.mention if winner_member else f"<@{top_uid}>"
        role_mention = winner_role.mention if winner_role else "**Задрот недели**"

        msg_text = (
            f"{WAVE_LINE}\n\n"
            f"@everyone\n\n"
            f"🏆 **Итоги недели в Штаб-квартире!**\n\n"
            f"Пришло время подвести статистику активности в голосовых каналах за прошедшие 7 дней:\n\n"
            f"{leaderboard_str}\n\n"
            f"🎮 **Самая активная игра недели:** {top_game_text}\n\n"
            f"👑 Звание {role_mention} на ближайшие 7 дней забирает {winner_mention}! Поздравляем с заслуженным статусом, счётчики обнулены — новая неделя стартовала!"
        )
        await announce_channel.send(msg_text)

    stats_data["voice_minutes"] = {}
    stats_data["game_minutes"] = {}
    stats_data["last_winner_id"] = sorted_users[0][0] if sorted_users else None
    await save_stats()

@bot.command(name="test_stats")
@commands.has_role("👑・Основатель")
async def test_stats(ctx):
    try:
        await ctx.message.delete()
    except discord.Forbidden:
        pass

    db_channel_id = int(os.environ.get("DB_CHANNEL_ID", 0))
    role_id = int(os.environ.get("WINNER_ROLE_ID", 0))

    db_channel = bot.get_channel(db_channel_id)
    winner_role = ctx.guild.get_role(role_id)

    if winner_role:
        try:
            await ctx.author.add_roles(winner_role, reason="Тестовая проверка выдачи роли")
        except discord.Forbidden:
            if db_channel:
                await db_channel.send("⚠️ Ошибка: у бота не хватает прав или его роль стоит ниже роли победителя!")
            return

    voice_dict = stats_data.get("voice_minutes", {})
    sorted_users = sorted(voice_dict.items(), key=lambda x: x[1], reverse=True)

    if sorted_users:
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        leaderboard_lines = []
        for idx, (uid, mins) in enumerate(sorted_users[:5]):
            member = ctx.guild.get_member(int(uid))
            name = member.mention if member else f"<@{uid}>"
            leaderboard_lines.append(f"{medals[idx]} {name} — **{format_time(mins)}**")
        leaderboard_str = "\n".join(leaderboard_lines)
    else:
        leaderboard_str = f"🥇 {ctx.author.mention} — **0 мин.**"

    game_dict = stats_data.get("game_minutes", {})
    if game_dict:
        top_game, game_mins = max(game_dict.items(), key=lambda x: x[1])
        top_game_text = f"**{top_game}** ({format_time(game_mins)})"
    else:
        top_game_text = "**Нет данных** (0 мин.)"

    role_mention = winner_role.mention if winner_role else "**Задрот недели**"
    test_msg = (
        f"{WAVE_LINE}\n\n"
        f"🧪 **[ТЕСТОВЫЙ ОТЧЁТ] Итоги недели в Штаб-квартире!**\n\n"
        f"Пришло время подвести статистику активности в голосовых каналах за прошедшие 7 дней:\n\n"
        f"{leaderboard_str}\n\n"
        f"🎮 **Самая активная игра недели:** {top_game_text}\n\n"
        f"👑 Звание {role_mention} на ближайшие 7 дней забирает {ctx.author.mention}! Проверка выдачи роли прошла успешно."
    )

    if db_channel:
        await db_channel.send(test_msg)

@bot.event
async def on_ready():
    print(f"Бот {bot.user} запущен!")
    await load_stats()
    if not track_activity.is_running():
        track_activity.start()
    if not weekly_report_check.is_running():
        weekly_report_check.start()

if __name__ == "__main__":
    keep_alive()
    TOKEN = os.environ.get("TOKEN")
    bot.run(TOKEN)
