"""Prepare residents independently of the services deployed in a world."""

import json
from pathlib import Path

from .interview import InterviewError, generate_interviews, profile_hash, read_personas


def createpersonas(path, interviews=None, *, seed_manifest=None, model_settings=None):
    """Load the roster, optionally conducting or resuming interviews before assembly."""
    personas = read_personas(Path(path))
    if seed_manifest:
        if not interviews:
            raise ValueError('Provide --personas to save the generated interviews.')
        generate_interviews(personas, Path(interviews), seed_manifest=Path(seed_manifest),
                            config=model_settings or {}, resume=True)
    if interviews:
        for person_id, persona in personas.items():
            directory = Path(interviews) / f'{person_id}.wiki'
            for entry in ('persona.json', 'wiki/index.md', 'raw/interview.md'):
                if not (directory / entry).is_file():
                    raise InterviewError(f'Missing {directory / entry}. Generate interviews for this roster first.')
            archive = json.loads((directory / 'persona.json').read_text(encoding='utf-8'))
            if archive['id'] != person_id or archive['profile_sha256'] != profile_hash(persona):
                raise InterviewError(f'Interview does not match the profile for {persona["name"]}.')
            persona['overview'] = [entry['text'] for entry in archive['overview']]
            persona['interview'] = str(directory.resolve())
    return list(personas.values())
