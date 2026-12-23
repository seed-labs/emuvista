# Reproduce the original E99 resident interviews

E99 is an example of the [resident interview generator](../emuvista/persona/).
These commands reuse the original Alterity seed stories for Alice, Bob, Carol,
Dave, and Erin with the resident profiles in this checkout. The model may
produce different wording on a new run.

From the repository root, follow the [persona README](../emuvista/persona/README.md#run-the-published-park-guide-for-a-batch) to configure the model,
activate the Python environment, and extract the Park guide to
`.runtime/park-guide/guide.json`. Then run the steps here from the repository root.

## Download the five Alterity stories

The seeds are synthetic backstories from the `default` configuration of
[SuhongMoon/alterity_backstory](https://huggingface.co/datasets/SuhongMoon/alterity_backstory),
in the `train` split. The row numbers below are zero-based `row_idx` values from
the Hugging Face Dataset Viewer API.

| Resident | Alterity row | Local seed filename |
| --- | ---: | --- |
| Alice | 118 | `Alice-118.json` |
| Bob | 123 | `Bob-123.json` |
| Carol | 112 | `Carol-112.json` |
| Dave | 117 | `Dave-117.json` |
| Erin | 119 | `Erin-119.json` |

Fetch the small slice containing those rows, then verify each story's SHA-256
against the input used for the original run. The script writes one JSON seed per
resident under `.runtime/e99-park-interviews/seeds/`.

```sh
mkdir -p .runtime/e99-park-interviews/seeds
curl -fsSL --retry 3 --max-time 60 \
  'https://datasets-server.huggingface.co/rows?dataset=SuhongMoon%2Falterity_backstory&config=default&split=train&offset=112&length=12' \
  -o .runtime/e99-park-interviews/alterity-rows.json

python - <<'PY'
import hashlib
import json
from pathlib import Path

root = Path('.runtime/e99-park-interviews')
rows = {row['row_idx']: row for row in json.loads((root / 'alterity-rows.json').read_text())['rows']}
stories = {
    118: ('Alice', 'a883fcb7d2695aef5e075a0757fc0d6255644dbb9603c3a97e2acde7e144e70e'),
    123: ('Bob', '85839f11e0d1e6aa9af0479340e99dcddcdfde9c8394f1f529c6642d5fac224b'),
    112: ('Carol', '34e82d8bbe81d71ac0e57f610002f41e084e58660d9aff2dd6187af0c9dfa0a4'),
    117: ('Dave', '85576d3196cabfa9961d36d8b1ac5cf8e6d769bbd272c0ce95428e1eed6f2570'),
    119: ('Erin', 'a1c2e9889d6a8409a85bd853a0b137482dffb7f8d763fa7d80201b06315e8618'),
}
personas_file = Path('experiments/E99_virtual_world_with_agents/personas.json')
resident_ids = {persona['name']: persona['id'] for persona in json.loads(personas_file.read_text(encoding='utf-8'))['personas']}
manifest = {}
for index, (name, expected_hash) in stories.items():
    row = rows.get(index)
    if row is None or row.get('truncated_cells'):
        raise SystemExit(f'Alterity row {index} is missing or incomplete')
    story = row['row']['text']
    if hashlib.sha256(story.strip().encode('utf-8')).hexdigest() != expected_hash:
        raise SystemExit(f'Alterity story changed for {name} at row {index}')
    output = root / 'seeds' / f'{name}-{index}.json'
    output.write_text(json.dumps({'row': index, 'text': story}, ensure_ascii=False) + '\n', encoding='utf-8')
    manifest[resident_ids[name]] = output.relative_to(root).as_posix()
    print(output)
(root / 'seeds.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
PY
```

## Generate the five interviews

The seed download writes `.runtime/e99-park-interviews/seeds.json`, which maps
the five E99 resident UUIDs to the downloaded stories. Pass that manifest and
E99's [personas.json](../experiments/E99_virtual_world_with_agents/personas.json)
to the shared generator.

```sh
python -m emuvista.persona \
  --personas-file experiments/E99_virtual_world_with_agents/personas.json \
  --seed-manifest .runtime/e99-park-interviews/seeds.json \
  --guide .runtime/park-guide/guide.json --max-followups 0 --same-model \
  --output-dir .runtime/e99-park-interviews/interviews --resume
```

This uses all 109 prompts per resident and the configured model for both
answering and consistency review. The original run used `gpt-oss-120b`.
Expect at least 1,095 model requests for a clean run. Rerun the same command
after an interruption. The output folder contains one transcript JSON and
one Wiki per resident, including a structured persona.json that E99 reads during compilation.
Follow the [E99 instructions](../experiments/E99_virtual_world_with_agents/README.md#generated-personas)
to compile with `--personas` alone and reuse these results.
