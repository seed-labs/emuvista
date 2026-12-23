"""Generate Park-style interviews and wikis for residents of a simulated world."""

import argparse
from pathlib import Path

from .interview import InterviewError, generate_interviews, model_settings, read_personas


def main():
    parser = argparse.ArgumentParser(prog='python -m emuvista.persona', description=__doc__)
    parser.add_argument('--personas-file', type=Path, required=True, help='Resident profiles for this world')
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
        personas = read_personas(args.personas_file)
        generate_interviews(personas, args.output_dir, seed_manifest=args.seed_manifest,
                            resident=args.resident, seed=args.seed, config=model_settings(args.env_file),
                            guide=args.guide, max_followups=args.max_followups, resume=args.resume,
                            review_env_file=args.review_env_file, same_model=args.same_model)
    except (OSError, ValueError, InterviewError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
