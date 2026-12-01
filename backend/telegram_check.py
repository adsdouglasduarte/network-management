import argparse
import getpass
import http.client
import json
import re
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path
from time import sleep
from uuid import uuid4

from .storage import initialize, provision, receive_events, receive_heartbeat, register_device, token_digest
from .telegram import TelegramDestination, activate, delivery_status, run_telegram


def find_private_chats(token: str) -> list[int]:
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=10)
    try:
        connection.request(
            "POST", f"/bot{token}/getUpdates",
            json.dumps({"limit": 100, "timeout": 0}),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status == 409:
            raise ValueError("O bot já tem um webhook ou outro leitor ativo. Use --chat-id se souber o ID.")
        if response.status != 200:
            raise ValueError(f"O Telegram recusou a consulta (HTTP {response.status}).")
        body = response.read(1048577)
        if len(body) > 1048576:
            raise ValueError("Resposta extensa. Informe o ID privado com --chat-id.")
        try:
            data = json.loads(body)
        except (ValueError, RecursionError) as error:
            raise ValueError("O Telegram retornou uma resposta inválida.") from error
        if not isinstance(data, dict) or data.get("ok") is not True or not isinstance(data.get("result"), list):
            raise ValueError("O Telegram não confirmou a consulta.")
    except (OSError, http.client.HTTPException) as error:
        raise ValueError("Não foi possível consultar o Telegram.") from error
    finally:
        connection.close()

    candidates = set()
    for update in data["result"]:
        if not isinstance(update, dict):
            continue
        message = update.get("message")
        if not isinstance(message, dict):
            continue
        chat, text = message.get("chat"), message.get("text")
        if not isinstance(chat, dict) or chat.get("type") != "private" or not isinstance(text, str):
            continue
        words = text.split(maxsplit=1)
        if words and words[0].split("@", 1)[0] == "/start" and type(chat.get("id")) is int:
            candidates.add(chat["id"])
    return sorted(candidates)


def run_trial(destination: TelegramDestination) -> tuple[int | None, int | None]:
    with tempfile.TemporaryDirectory(prefix="monitor-telegram-teste-") as folder:
        database = Path(folder) / "teste.sqlite3"
        initialize(database)
        agent, agent_token = provision(database)
        digest = token_digest(agent_token)
        device = str(uuid4())
        register_device(database, agent, device, "[TESTE] Equipamento fictício")
        activate(database, agent, destination, datetime.now(timezone.utc))
        receive_heartbeat(database, digest, "0.1.0")
        message_ids = []
        for status in ("unavailable", "online"):
            event_id = str(uuid4())
            receive_events(database, digest, [{
                "event_id": event_id, "device_id": device, "type": "status_changed",
                "status": status, "observed_at": datetime.now(timezone.utc).isoformat(),
            }])
            sent = run_telegram(database, agent, destination, once=True)
            delivery = next(
                (item for item in delivery_status(database, agent) if item["event_id"] == event_id), None
            )
            message_ids.append(delivery["message_id"] if sent and delivery else None)
            if message_ids[-1] is None:
                break
            if status == "unavailable":
                sleep(1)
        return (message_ids[0], message_ids[1] if len(message_ids) > 1 else None)


def main(trial=run_trial) -> None:
    parser = argparse.ArgumentParser(description="Testar uma queda e recuperação fictícias no Telegram")
    parser.add_argument("--chat-id", type=int, help="ID positivo de um chat privado autorizado")
    args = parser.parse_args()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Token do bot (oculto): ").strip()
        if not re.fullmatch(r"[0-9]{1,16}:[A-Za-z0-9_-]{20,100}", token):
            raise ValueError("Formato de token inválido.")
        chat_id = args.chat_id
        if chat_id is None:
            candidates = find_private_chats(token)
            if not candidates:
                raise ValueError("Nenhum /start privado encontrado. Envie /start novamente ou informe --chat-id.")
            if len(candidates) > 1:
                print("Chats privados candidatos:", ", ".join(map(str, candidates)))
                chat_id = int(input("Digite o ID privado autorizado: ").strip())
                if chat_id not in candidates:
                    raise ValueError("O ID não corresponde a um dos chats encontrados.")
            else:
                chat_id = candidates[0]
        if not 0 < chat_id < 2**52:
            raise ValueError("Informe o ID positivo do seu chat privado.")
        confirm = input(f"Enviar dois alertas fictícios ao chat {chat_id}? Digite SIM: ")
        if confirm.strip().upper() != "SIM":
            print("Teste cancelado.")
            return
        outage, recovery = trial(TelegramDestination(token, chat_id))
        if outage is None or recovery is None:
            parser.exit(1, "O teste não confirmou as duas entregas. Confira o chat antes de repetir.\n")
        print(f"Telegram confirmou a queda (mensagem {outage}) e a recuperação (mensagem {recovery}).")
    except getpass.GetPassWarning:
        parser.exit(1, "Abra um terminal interativo para informar o token com segurança.\n")
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nTeste interrompido.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
