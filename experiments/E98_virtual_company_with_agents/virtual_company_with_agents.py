#!/usr/bin/env python3
"""Run 18 DSH employees and scripted visitors in the H98 company."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from examples.H98_virtual_company import virtual_company as company
from experiments.E98_virtual_company_with_agents.residents import Residents
from experiments.E98_virtual_company_with_agents.visitor_activity import install_visitors


def main():
    args = company.parse_args(__doc__)
    try:
        residents = Residents()
    except ValueError as error:
        raise SystemExit(str(error)) from error
    logins = company.initial_logins(args.state)
    emu, bundles = company.createworld(args.state, logins, application_rules=residents.application_rules())
    residents.bind(emu)
    project = company.compile_company(emu, bundles, args, logins)
    residents.install(args.output, project)
    install_visitors(args.output, project)
    company.write_compose(args.output, project, 'e98')


if __name__ == '__main__':
    main()
