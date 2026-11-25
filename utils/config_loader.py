import yaml
import json
import os

config_path = "config.yml"
if os.path.exists(config_path):
    with open(config_path, "r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file) or {}
else:
    config = {}

def load_active_channels() -> dict:
    if os.path.exists("active_channels.json"):
        with open("active_channels.json", "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

lang_file_path = os.path.join("lang", f"{config.get('LANGUAGE', 'en')}.yml")
if os.path.exists(lang_file_path):
    with open(lang_file_path, "r", encoding="utf-8") as lang_file:
        current_language = yaml.safe_load(lang_file) or {}
else:
    current_language = {}

def load_instructions() -> dict:
    instructions = {}
    if os.path.exists("instructions"):
        for file_name in os.listdir("instructions"):
            if file_name.endswith(".txt"):
                file_path = os.path.join("instructions", file_name)
                with open(file_path, "r", encoding="utf-8") as file:
                    instructions[file_name.split(".")[0]] = file.read()
    return instructions

instructions = load_instructions()
