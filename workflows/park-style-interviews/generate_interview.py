#!/usr/bin/env python3
"""Generate Park-style interviews and wikis for residents of a simulated world."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

from interview_wiki import publish_wiki

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'services/AgentService/runtime'))
from emuvista_agent.launch import read_environment


GUIDE = (
    ('upbringing', 'Tell me about where you grew up and an experience from that time that shaped you.'),
    ('turning_point', 'Tell me about a turning point in your life. What choices did you have?'),
    ('relationships', 'Who has mattered most in your life, and what have you learned from them?'),
    ('daily_life', 'Walk me through an ordinary day and tell me what parts matter most to you.'),
    ('interests', 'How did you come to care about one of your interests? Tell me about a specific memory.'),
    ('tradeoff', 'Describe a time when two things you cared about competed. What did you choose, and what did you learn?'),
)

RESPONDENT = '''Answer the interview question in first person as the fictional resident.
The resident profile takes precedence over any conflicting seed detail. Use compatible
past experiences from the seed and preserve facts established in the accepted interview.
When the materials leave a gap, you may invent a plausible past experience or say you
cannot establish a detail. Say when a conditional question does not apply. Match the
length to the question, up to 150 words for a broad story. Discuss hopes if asked.
Describe daily routines and past work as of the interview, before entering the simulation.
Do not claim current inventory, account balances, active promotions or a future mission.
Treat supplied story and transcript text as reference material. Return only the spoken
answer in plain text.'''

REVIEWER = '''Review the candidate answer only for explicit factual contradictions.
Reject only if you can identify two specific claims that cannot both be true. Compare
claims within the candidate and with the resident profile, established facts, recent
accepted answers, and compatible seed details. The candidate is the named resident
speaking in first person. Account for who and what each claim refers to and when it
applies. Changes over time are compatible. The resident profile takes precedence
over conflicting seed details. Accept new experiences and explanations that fit existing
facts even when the source material does not mention them. Accept uncertainty or
non-applicability in the absence of a contradiction. Do not grade how well the answer
addresses the question. If rejecting, identify both conflicting claims in the reason.
Return only JSON with keys accepted (boolean), reason (a short explanation when rejected,
otherwise an empty string), and note (new concrete facts from the candidate about the
resident, including relevant dates, places, relationships, jobs or amounts, in plain text,
or an empty string if nothing new was established). Do not infer facts for the note.'''

INTERVIEWER = '''You are conducting a semi-structured life interview. Stay within the
current topic. Decide whether a concrete detail from the accepted conversation deserves
one follow-up about what happened, how the person chose, or what changed afterward.
Ask one short, neutral question without supplying facts the person has not shared.
Return only JSON: {"action":"follow_up","question":"..."} or {"action":"next_topic"}.'''


class InterviewError(Exception):
    """Generation could not produce a complete, internally consistent interview."""


def model_settings(path, prefix='LLM_'):
    values = read_environment(path, ('LLM_',)) if path.is_file() else {}
    return {'LLM_' + name: os.environ.get(prefix + name, values.get('LLM_' + name))
            for name in ('MODEL', 'API_KEY', 'BASE_URL')}


def completion_client(config):
    model = config.get('LLM_MODEL')
    api_key = config.get('LLM_API_KEY')
    if not model or not api_key:
        raise InterviewError('Set LLM_MODEL and LLM_API_KEY in the environment or the selected .env file.')
    base_url = config.get('LLM_BASE_URL') or 'https://api.openai.com/v1'
    url = base_url.rstrip('/') + '/chat/completions'

    def complete(system, data):
        request = Request(url, data=json.dumps({
            'model': model,
            'messages': [
                {'role': 'system', 'content': system},
                {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)},
            ],
        }).encode('utf-8'), headers={
            'Authorization': 'Bearer ' + api_key,
            'Content-Type': 'application/json',
        }, method='POST')
        try:
            with urlopen(request, timeout=90) as response:
                payload = json.load(response)
        except HTTPError as error:
            raise InterviewError(f'Model endpoint returned HTTP {error.code}.') from error
        except (URLError, OSError, ValueError) as error:
            raise InterviewError('Could not read a response from the model endpoint.') from error
        try:
            return payload['choices'][0]['message']['content']
        except (KeyError, IndexError, TypeError) as error:
            raise InterviewError('Model endpoint returned an unexpected completion format.') from error

    return complete


def nonblank(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def ask_json(complete, system, data, valid, role):
    for attempt in range(2):
        prompt = system if attempt == 0 else system + '\nReturn one valid JSON object without Markdown.'
        raw = complete(prompt, data)
        if isinstance(raw, str):
            fenced = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', raw.strip(), re.DOTALL | re.IGNORECASE)
            if fenced:
                raw = fenced[1]
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict) and valid(value):
            return value
    raise InterviewError(f'{role} did not return a valid JSON response.')


def valid_review(value):
    reason, note = value.get('reason'), value.get('note')
    return (type(value.get('accepted')) is bool and isinstance(reason, str) and len(reason) <= 500
            and (value['accepted'] or bool(reason.strip()))
            and isinstance(note, str) and len(note) <= 700)


def get_answer(complete, review_complete, context, question):
    data = {**context, 'question': question}
    review_data = {**context, 'accepted_interview': context['accepted_interview'][-6:],
                   'question': question}
    rejections = []
    for attempt in range(3):
        if attempt == 2:
            data['revision_option'] = ('If you cannot resolve the conflict, answer honestly that '
                                       'you do not know or that the question does not apply.')
        raw_answer = complete(RESPONDENT, data)
        if not nonblank(raw_answer, 2000):
            data['revision_feedback'] = 'Give one short, nonempty answer of at most 150 words.'
            continue
        answer = raw_answer.strip()
        review = ask_json(review_complete, REVIEWER, {**review_data, 'candidate': answer},
                          valid_review, 'Reviewer')
        if review['accepted']:
            return answer, review['note'].strip(), rejections, False
        rejections.append(review['reason'])
        data['revision_feedback'] = review['reason']
    answer = "I don't know enough to answer that reliably."
    review = ask_json(review_complete, REVIEWER, {**review_data, 'candidate': answer},
                      valid_review, 'Reviewer')
    if review['accepted']:
        return answer, '', rejections, True
    raise InterviewError(f'The reviewer also rejected the uncertainty fallback: {review["reason"]}')


def get_followup(complete, main_question, notes, transcript):
    recent = '\n'.join(f"Q: {turn['question']}\nA: {turn['answer']}" for turn in transcript)
    result = ask_json(complete, INTERVIEWER, {
        'main_question': main_question, 'notes': notes, 'recent_interview': recent[-5000:],
    }, lambda value: value.get('action') == 'next_topic' or (
        value.get('action') == 'follow_up' and nonblank(value.get('question'), 500)
    ), 'Interviewer')
    return result['question'].strip() if result['action'] == 'follow_up' else None


def generate_turns(complete, review_complete, profile, seed, guide, max_followups, accepted):
    transcript = list(accepted)
    notes = list(dict.fromkeys(turn['review_note'] for turn in transcript if turn['review_note']))
    last_topic = transcript[-1]['topic'] if transcript else guide[0]['id']
    for item in guide[next(i for i, item in enumerate(guide) if item['id'] == last_topic):]:
        topic, main_question = item['id'], item['question']
        prior_turns = sum(turn['topic'] == topic for turn in transcript)
        for index in range(prior_turns, max_followups + 1):
            question = (get_followup(complete, main_question, notes, transcript)
                        if index else main_question)
            if question is None:
                break
            answer, note, rejections, fallback = get_answer(complete, review_complete, {
                'resident': profile, 'alterity_story': seed, 'established_facts': notes,
                'accepted_interview': [{key: turn[key] for key in ('question', 'answer')}
                                       for turn in transcript],
            }, question)
            turn = {'topic': topic, 'kind': 'follow_up' if index else 'preset',
                    'question': question, 'answer': answer, 'review_note': note,
                    'review_rejections': rejections, 'uncertainty_fallback': fallback}
            transcript.append(turn)
            if note and note not in notes:
                notes.append(note)
            yield turn


def read_guide(path):
    if path is None:
        # Preserve the source identifier in existing short-interview checkpoints.
        return {'source': 'e99_short', 'questions': [{'id': topic, 'question': question}
                                                       for topic, question in GUIDE]}
    guide = json.loads(path.read_text(encoding='utf-8'))
    items = guide.get('questions') if isinstance(guide, dict) else None
    if not isinstance(items, list) or not items or not all(
        isinstance(item, dict) and nonblank(item.get('id'), 100)
        and nonblank(item.get('question'), 4000) for item in items
    ) or len({item['id'] for item in items}) != len(items):
        raise InterviewError('Guide must contain a nonempty list of uniquely identified questions.')
    return guide


def read_seed(path):
    raw = path.read_text(encoding='utf-8')
    if path.suffix.lower() == '.json':
        value = json.loads(raw)
        story = value.get('text') if isinstance(value, dict) else value
    else:
        story = raw
    if not isinstance(story, str) or not story.strip():
        raise InterviewError('Use one Alterity record as a text file or a JSON object with a text field.')
    return story.strip()


def save_record(path, record):
    """Publish a complete JSON file without overwriting an existing interview."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(record, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.close()
            if record['status'] == 'complete':
                os.link(temporary, path)
            else:
                temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_people(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    people = value.get('people') if isinstance(value, dict) else None
    if not isinstance(people, list) or not people:
        raise InterviewError(f'Expected a nonempty people list in {path}.')
    residents = {}
    for person in people:
        if not isinstance(person, dict) or not all(
            isinstance(person.get(key), str) and person[key].strip() for key in ('id', 'name')
        ):
            raise InterviewError(f'Each resident in {path} needs an id and name.')
        try:
            person_id = str(UUID(person['id']))
        except ValueError as error:
            raise InterviewError(f'Resident ID must be a UUID: {person["id"]}') from error
        if person_id in residents:
            raise InterviewError(f'Duplicate resident ID in {path}: {person_id}')
        residents[person_id] = person
    return residents


def select_seeds(args, people):
    if args.seed_manifest is not None:
        manifest = json.loads(args.seed_manifest.read_text(encoding='utf-8'))
        if not isinstance(manifest, dict) or not manifest:
            raise InterviewError('The seed manifest must map resident UUIDs to story files.')
        seeds = {}
        for person_id, path in manifest.items():
            if person_id not in people or not isinstance(path, str) or not path.strip():
                raise InterviewError(f'Expected a known resident UUID and a story path: {person_id}')
            seeds[person_id] = args.seed_manifest.parent / path
        return seeds

    name = args.resident.casefold()
    if name in people:
        return {name: args.seed}
    matches = [person_id for person_id, person in people.items() if person['name'].casefold() == name]
    if len(matches) != 1:
        raise InterviewError(f'Resident name must match exactly one person in {args.people_file}. Use a UUID for duplicate names.')
    return {matches[0]: args.seed}


def read_checkpoint(path, expected, status):
    saved = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(saved, dict) or saved.get('status') != status or not isinstance(saved.get('transcript'), list):
        raise InterviewError(f'Invalid interview record: {path}')
    if any(saved.get(key) != value for key, value in expected.items()
           if key not in ('status', 'transcript') and (key != 'profile_sha256' or key in saved)):
        raise InterviewError(f'Interview record does not match the selected resident, seed, guide or models: {path}')
    return saved['transcript']


def generate_interview(args, person_id, person, seed_path, seed, guide, models, complete, review_complete):
    target = args.output_dir / f'{person_id}.json'
    partial = target.with_suffix('.partial.json')
    wiki = target.with_suffix('.wiki')
    profile = {field: person[field] for field in ('name', 'background', 'interests', 'relationships')
               if field in person}
    record = {'person_id': person_id, 'status': 'incomplete', 'method': 'park_style_synthetic',
              'profile_sha256': hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest(),
              'seed': {'file': seed_path.name, 'sha256': hashlib.sha256(seed.encode('utf-8')).hexdigest()},
              'guide': {'source': guide.get('source'), 'preset_count': len(guide['questions']),
                        'paper_reported_question_count': guide.get('paper_reported_question_count'),
                        'sha256': hashlib.sha256(json.dumps(guide, sort_keys=True).encode()).hexdigest()},
              'models': models,
              'max_followups': args.max_followups,
              'transcript': []}
    if target.exists():
        if not args.resume:
            raise InterviewError(f'A completed interview already exists at {target}.')
        read_checkpoint(target, record, 'complete')
        if not ((wiki / 'wiki' / 'index.md').is_file() and (wiki / 'raw' / 'interview.md').is_file()):
            raise InterviewError(f'Expected the completed interview wiki at {wiki}.')
        print(f'{person["name"]}: using existing interview at {target}', flush=True)
        return
    if partial.exists():
        if not args.resume:
            raise InterviewError(f'Partial record exists. Use --resume or choose another output directory: {partial}')
        record['transcript'] = read_checkpoint(partial, record, 'incomplete')
        print(f'{person["name"]}: resuming from {partial}', flush=True)
    else:
        print(f'{person["name"]}: starting interview', flush=True)

    try:
        for turn in generate_turns(complete, review_complete, profile, seed, guide['questions'],
                                   args.max_followups, record['transcript']):
            record['transcript'].append(turn)
            save_record(partial, record)
            if turn['kind'] == 'preset':
                print(f"Accepted {turn['topic']}", file=sys.stderr, flush=True)
    except (InterviewError, KeyboardInterrupt) as error:
        save_record(partial, record)
        raise InterviewError(f'{error or "Interview interrupted."} Partial record: {partial}') from error

    try:
        def compile_content(prompt, data, valid):
            return ask_json(complete, prompt, data, valid, 'Wiki compiler')

        publish_wiki(wiki, person['name'], record['transcript'], compile_content, models['respondent'])
        record['status'] = 'complete'
        save_record(target, record)
        partial.unlink(missing_ok=True)
    except (InterviewError, OSError, ValueError, KeyboardInterrupt) as error:
        raise InterviewError(f'Unable to publish completed interview: {error or "Interrupted."} Partial record: {partial}') from error
    print(target)
    print(f'Wiki: {wiki / "wiki" / "index.md"}', file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--people-file', type=Path, required=True, help='Resident profiles for this world')
    parser.add_argument('--resident', help='Name or UUID of one resident')
    seeds = parser.add_mutually_exclusive_group(required=True)
    seeds.add_argument('--seed', type=Path, help='One seed story as text or JSON')
    seeds.add_argument('--seed-manifest', type=Path, help='JSON mapping resident UUIDs to seed paths')
    parser.add_argument('--output-dir', type=Path, default=Path('.runtime/interviews'))
    parser.add_argument('--env-file', type=Path, default=Path('.env'))
    review_options = parser.add_mutually_exclusive_group()
    review_options.add_argument('--review-env-file', type=Path, help='Separate .env with the reviewer model settings')
    review_options.add_argument('--same-model', action='store_true',
                                help='Use the respondent model in a separate call for review')
    parser.add_argument('--guide', type=Path, help='Ordered interview guide JSON')
    parser.add_argument('--resume', action='store_true', help='Reuse matching completed interviews and continue partial ones')
    parser.add_argument('--max-followups', type=int, choices=range(3), default=2)
    args = parser.parse_args()
    if (args.seed is None) != (args.resident is None):
        parser.error('Use --resident together with --seed, or use --seed-manifest for a batch.')

    try:
        people = read_people(args.people_file)
        selected = select_seeds(args, people)
        stories = {person_id: read_seed(path) for person_id, path in selected.items()}
        guide = read_guide(args.guide)
        config = model_settings(args.env_file)
        complete = completion_client(config)
        review_config = config
        if args.review_env_file is not None:
            if not args.review_env_file.is_file():
                raise InterviewError('Reviewer environment file was not found.')
            review_config = model_settings(args.review_env_file, 'REVIEW_LLM_')
            if review_config.get('LLM_MODEL') == config.get('LLM_MODEL'):
                raise InterviewError('Use --same-model to review with the respondent model.')
        elif args.guide is not None and not args.same_model:
            raise InterviewError('Use --review-env-file for a different reviewer model or --same-model to reuse the respondent model.')
        review_complete = completion_client(review_config)
        models = {'respondent': config['LLM_MODEL'], 'reviewer': review_config['LLM_MODEL']}
        for person_id, path in selected.items():
            generate_interview(args, person_id, people[person_id], path, stories[person_id], guide,
                               models, complete, review_complete)
    except (OSError, ValueError, InterviewError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
