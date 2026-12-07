import os
import time
import secrets
import logging

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
from health import start_health_server
# --------------------------------------------------
# CONFIGURACIÓN
# --------------------------------------------------

load_dotenv()

TOKEN = os.getenv("DISCORD_BOT_TOKEN")
GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0"))

CONFERENCE_CODE = os.getenv("PYDAY_CONFERENCE_CODE", "")
WORKSHOP_CODE = os.getenv("PYDAY_WORKSHOP_CODE", "")

PARTICIPANT_ROLE_ID = int(os.getenv("PARTICIPANT_ROLE_ID", "0"))
WORKSHOP_ROLE_ID = int(os.getenv("WORKSHOP_ROLE_ID", "0"))

if not TOKEN:
    raise RuntimeError("Falta DISCORD_BOT_TOKEN")

if not GUILD_ID or not PARTICIPANT_ROLE_ID or not WORKSHOP_ROLE_ID:
    raise RuntimeError("Revisa los IDs del servidor y de los roles")

if not CONFERENCE_CODE or not WORKSHOP_CODE:
    raise RuntimeError("Debes configurar ambos códigos")

if CONFERENCE_CODE.strip().upper() == WORKSHOP_CODE.strip().upper():
    raise RuntimeError("Los códigos de conferencia y taller deben ser distintos")


GUILD_OBJECT = discord.Object(id=GUILD_ID)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Intentos fallidos en memoria: user_id -> (cantidad, inicio)
failed_attempts = {}
MAX_ATTEMPTS = 5
WINDOW_SECONDS = 15 * 60


# --------------------------------------------------
# FUNCIONES DE VERIFICACIÓN
# --------------------------------------------------


def normalize_code(code: str) -> str:
    return code.strip().upper()


def check_code(code: str):
    submitted = normalize_code(code)

    if secrets.compare_digest(submitted, normalize_code(CONFERENCE_CODE)):
        return "conference"

    if secrets.compare_digest(submitted, normalize_code(WORKSHOP_CODE)):
        return "workshop"

    return None


def is_rate_limited(user_id: int) -> bool:
    now = time.time()
    attempts = failed_attempts.get(user_id)

    if attempts is None:
        return False

    count, started_at = attempts

    if now - started_at >= WINDOW_SECONDS:
        failed_attempts.pop(user_id, None)
        return False

    return count >= MAX_ATTEMPTS


def register_failed_attempt(user_id: int):
    now = time.time()
    attempts = failed_attempts.get(user_id)

    if attempts is None or now - attempts[1] >= WINDOW_SECONDS:
        failed_attempts[user_id] = (1, now)
    else:
        count, started_at = attempts
        failed_attempts[user_id] = (count + 1, started_at)


# --------------------------------------------------
# FORMULARIO DE VERIFICACIÓN
# --------------------------------------------------


class VerificationModal(discord.ui.Modal):
    def __init__(self):
        super().__init__(title="Verificación PyDay La Paz 2026", timeout=300)

        self.code_input = discord.ui.TextInput(
            label="Introduce tu código de inscripción",
            placeholder="Escribe aquí tu código",
            required=True,
            min_length=4,
            max_length=100,
            style=discord.TextStyle.short,
        )

        self.add_item(self.code_input)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        if interaction.guild_id != GUILD_ID:
            await interaction.followup.send(
                "Este código de verificación no está disponible aquí.", ephemeral=True
            )
            return

        user_id = interaction.user.id

        if is_rate_limited(user_id):
            await interaction.followup.send(
                "Has alcanzado el máximo de intentos. "
                "Inténtalo nuevamente dentro de 15 minutos.",
                ephemeral=True,
            )
            return

        result = check_code(self.code_input.value)

        if result is None:
            register_failed_attempt(user_id)

            await interaction.followup.send(
                "El código ingresado no es válido. "
                "Revisa el código que recibiste por correo.",
                ephemeral=True,
            )
            return

        guild = interaction.guild
        member = interaction.user

        if not isinstance(member, discord.Member):
            await interaction.followup.send(
                "No pude identificar tu membresía en el servidor.", ephemeral=True
            )
            return

        participant_role = guild.get_role(PARTICIPANT_ROLE_ID)
        workshop_role = guild.get_role(WORKSHOP_ROLE_ID)

        if participant_role is None or workshop_role is None:
            await interaction.followup.send(
                "No se encontraron los roles configurados. "
                "Contacta con la organización.",
                ephemeral=True,
            )
            return

        roles_to_assign = [participant_role]

        if result == "workshop":
            roles_to_assign.append(workshop_role)

        try:
            missing_roles = [
                role for role in roles_to_assign if role not in member.roles
            ]

            if missing_roles:
                await member.add_roles(
                    *missing_roles, reason="Verificación de código PyDay La Paz 2026"
                )

        except discord.Forbidden:
            logging.exception("Discord rechazó la asignación de roles")

            await interaction.followup.send(
                "No pude asignarte los roles. "
                "La organización debe revisar los permisos del bot.",
                ephemeral=True,
            )
            return

        except discord.HTTPException:
            logging.exception("Error de Discord al asignar roles")

            await interaction.followup.send(
                "Ocurrió un error al asignar tus roles. " "Inténtalo más tarde.",
                ephemeral=True,
            )
            return

        failed_attempts.pop(user_id, None)

        if result == "conference":
            message = (
                "¡Código válido! Ya tienes el rol de participante "
                "de PyDay La Paz 2026."
            )
        else:
            message = (
                "¡Código válido! Ya tienes los roles de participante "
                "y tallerista de PyDay La Paz 2026."
            )

        await interaction.followup.send(message, ephemeral=True)


# --------------------------------------------------
# BOTÓN PERSISTENTE
# --------------------------------------------------


class VerificationView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Verificar mi inscripción",
        style=discord.ButtonStyle.primary,
        emoji="🔐",
        custom_id="pyday:verify_button",
    )
    async def verify_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(VerificationModal())


# --------------------------------------------------
# INICIALIZACIÓN DEL BOT
# --------------------------------------------------


class PyDayBot(commands.Bot):
    async def setup_hook(self):
        # Permite que el botón siga funcionando tras reiniciar el bot.
        self.add_view(VerificationView())

        # Registra el comando en el servidor específico.
        await self.tree.sync(guild=GUILD_OBJECT)

        logging.info("Comandos sincronizados con Discord")


intents = discord.Intents.default()

bot = PyDayBot(command_prefix="!", intents=intents)


# --------------------------------------------------
# COMANDO PARA PUBLICAR EL PANEL
# --------------------------------------------------


@bot.tree.command(
    name="publicar_verificacion",
    description="Publica el panel de verificación de PyDay",
    guild=GUILD_OBJECT,
)
@app_commands.checks.has_permissions(manage_guild=True)
async def publicar_verificacion(interaction: discord.Interaction):

    if interaction.channel is None:
        await interaction.response.send_message(
            "No pude encontrar el canal.", ephemeral=True
        )
        return

    embed = discord.Embed(
        title="Verificación de inscripción",
        description=(
            "¡Bienvenido a PyDay La Paz 2026!\n\n"
            "Para acceder a los canales del evento, "
            "presiona el botón y escribe el código "
            "que recibiste en tu correo electrónico.\n\n"
            "El formulario es privado: los demás participantes "
            "no podrán ver el código que ingreses."
        ),
        color=discord.Color.from_rgb(78, 167, 241),
    )

    embed.set_footer(text="PyDay La Paz 2026 | Comunidad Python La Paz")

    await interaction.channel.send(embed=embed, view=VerificationView())

    await interaction.response.send_message(
        "Panel de verificación publicado correctamente.", ephemeral=True
    )


@publicar_verificacion.error
async def publicar_verificacion_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
):
    if isinstance(error, app_commands.MissingPermissions):
        message = "Necesitas permiso de Administrar servidor para usar este comando."
    else:
        logging.exception("Error en /publicar_verificacion", exc_info=error)
        message = "Ocurrió un error al publicar el panel."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


# --------------------------------------------------
# EVENTOS
# --------------------------------------------------


@bot.event
async def on_ready():
    logging.info("Bot conectado como %s", bot.user)


# --------------------------------------------------
# EJECUCIÓN
# --------------------------------------------------

if __name__ == "__main__":
    health_server = start_health_server(bot)

    try:
        bot.run(TOKEN)
    finally:
        health_server.shutdown()
