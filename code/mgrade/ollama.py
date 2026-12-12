"""Run one local Ollama model and save each response as it completes."""

import json
from pathlib import Path
from time import perf_counter, sleep

import requests

from mgrade.prompts import clean_answer, language_guess, load_prompt, prompt_digest, prompt_paths
from mgrade.runlog import run_log

TIMING_FIELDS = (
    "load_duration", "prompt_eval_count", "prompt_eval_duration",
    "eval_count", "eval_duration", "total_duration",
)


class OllamaClient:
    def __init__(self, settings, *, session=None):
        self.settings = settings
        self.url = settings["url"].rstrip("/")
        self.session = requests.Session() if session is None else session

    def digest(self, tag):
        response = self.session.get(f"{self.url}/api/tags", timeout=20)
        response.raise_for_status()
        for model in response.json()["models"]:
            if tag in (model.get("name"), model.get("model")):
                return model["digest"]
        raise ValueError(f"Ollama model is not installed: {tag}")

    def options(self, stage):
        options = dict(self.settings["options"])
        options.pop("think", None)
        options["num_predict"] = self.settings["num_predict"][stage]
        return options

    def chat(self, tag, messages, stage, *, server_waits=(10, 30, 60)):
        # A server error (HTTP 5xx, e.g. a failed model load) is retried after a wait.
        # Only the successful request is timed; the number of server errors is recorded.
        server_errors = 0
        while True:
            start = perf_counter()
            response = self.session.post(
                f"{self.url}/api/chat",
                json={
                    "model": tag,
                    "messages": messages,
                    "stream": False,
                    "think": False,
                    "options": self.options(stage),
                    "keep_alive": self.settings["keep_alive"],
                },
                timeout=(15, 300),
            )
            wall_seconds = perf_counter() - start
            if getattr(response, "status_code", 200) < 500 or server_errors >= len(server_waits):
                break
            sleep(server_waits[server_errors])
            server_errors += 1
        response.raise_for_status()
        body = response.json()
        if body.get("done") is not True:
            raise ValueError(f"Ollama returned an incomplete response for {tag}.")
        return {
            "raw_output": body["message"]["content"],
            "prompt_sha256": prompt_digest(messages),
            "wall_seconds": wall_seconds,
            "done_reason": body.get("done_reason"),
            "server_errors": server_errors,
            **{field: body.get(field) for field in TIMING_FIELDS},
        }


def append_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as stream:
        stream.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))


def resume_records(path):
    if not path.exists():
        return
    with path.open("rb+") as stream:
        while True:
            offset = stream.tell()
            line = stream.readline()
            if not line:
                break
            try:
                row = json.loads(line)
            except ValueError:
                if line.endswith(b"\n"):
                    raise
                stream.truncate(offset)
                break
            if not line.endswith(b"\n"):
                stream.write(b"\n")
            yield row


def _process(client, prompt, source, model_tag, messages, stage):
    attempts = [client.chat(model_tag, messages, stage)]
    raw = attempts[0]["raw_output"]
    if stage == "writer":
        answer = clean_answer(raw)
        result = {"answer": answer, "answer_lang_guess": language_guess(answer)}
    else:
        label = prompt.parse_label(source["lang"], raw)
        if label is None:
            retry = [*messages, {"role": "assistant", "content": raw},
                     {"role": "user", "content": prompt.reminder}]
            attempts.append(client.chat(model_tag, retry, stage))
            label = prompt.parse_label(source["lang"], attempts[-1]["raw_output"])
        result = {"verdict": label or "unparsed"}
    result.update(attempts[-1])
    result["attempts"] = attempts
    result["retry_count"] = len(attempts) - 1
    result["wall_seconds"] = sum(row["wall_seconds"] for row in attempts)
    result["prompt_sha256"] = attempts[0]["prompt_sha256"]
    return result


def run_model(
    config, stage, model, items, *, sources, version=None, key_version="real",
    limit=None, client=None,
):
    settings = config["ollama"]
    tag = settings["models"][model]
    version = version or settings["prompt_version"]
    template, examples = prompt_paths(config.paths["prompts"], stage, version)
    prefix = "answers" if stage == "writer" else "marks_m3"
    path = config.paths["results"] / f"{prefix}_{model}.jsonl"
    client = client or OllamaClient(settings)
    options = client.options(stage)
    with run_log(
        "generate" if stage == "writer" else "mark", config,
        inputs=[*sources, template, examples], outputs=[path],
    ) as counts:
        counts.update(model=model, prompt_version=version, key_version=key_version, completed=0, skipped=0)
        prompt = load_prompt(template, examples, stage, config.languages)
        digest = client.digest(tag)
        counts["model_digest"] = digest
        saved = {}
        for row in resume_records(path):
            key = (row["item_id"], row.get("key_version", "real"), row["prompt_version"])
            if key in saved:
                raise ValueError(f"Duplicate saved response: {key} in {path}.")
            saved[key] = row

        for source in items if limit is None else items[:limit]:
            messages = prompt.messages(source, key_version=key_version)
            current_hash = prompt_digest(messages)
            key = (source["item_id"], key_version, version)
            previous = saved.get(key)
            if previous is not None:
                if (previous["model_digest"], previous["prompt_sha256"], previous["options"]) != (
                    digest, current_hash, options
                ):
                    raise ValueError(f"Saved response settings changed for {key}. Use a new run.")
                counts["skipped"] += 1
                continue
            result = _process(client, prompt, source, tag, messages, stage)
            record = {
                **source, **result, "model": model, "model_tag": tag, "model_digest": digest,
                "prompt_version": version, "key_version": key_version, "options": options,
            }
            if stage == "marker":
                record["marker"] = "m3"
                if key_version == "none":
                    record.update(key_qid=None, key_label=None)
                elif key_version == "swap":
                    record.update(key_qid=source["swap_key_qid"], key_label=source["swap_key_label"])
            append_record(path, record)
            saved[key] = record
            counts["completed"] += 1
    return path
