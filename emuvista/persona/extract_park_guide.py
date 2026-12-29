"""Extract the ordered interview guide from Table 7 of Park et al., arXiv:2411.10109v1."""

import argparse
import json
from pathlib import Path


def extract(pdf):
    import pdfplumber

    with pdfplumber.open(pdf) as paper:
        if len(paper.pages) != 65 or 'Table 7.' not in paper.pages[63].extract_text(x_tolerance=1.5):
            raise ValueError('Expected the 65-page arXiv v1 PDF with Table 7 ending on page 64.')
        rows = []
        for page in paper.pages[59:64]:
            tables = page.find_tables()
            if len(tables) != 1 or len(tables[0].columns) != 2:
                raise ValueError(f'Expected one two-column table on PDF page {page.page_number}.')
            for text, duration in tables[0].extract(x_tolerance=1.5):
                text = ' '.join((text or '').split())
                duration = (duration or '').strip()
                if not duration and rows and text:
                    rows[-1]['question'] += ' ' + text
                elif duration.isdigit() and int(duration) > 0 and text:
                    rows.append({'id': f'park-{len(rows) + 1:03d}', 'question': text,
                                 'seconds': int(duration), 'pdf_page': page.page_number})
                elif duration not in ('0', 'Time Limit (sec)'):
                    raise ValueError(f'Unrecognized table row on PDF page {page.page_number}.')
    if len(rows) != 109:
        raise ValueError(f'Expected 109 timed prompts in the published table, extracted {len(rows)}.')
    return {'source': 'https://arxiv.org/pdf/2411.10109v1#page=60',
            'paper_reported_question_count': 99, 'questions': rows}


def main():
    parser = argparse.ArgumentParser(prog='python -m emuvista.persona.extract_park_guide', description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        guide = extract(args.pdf)
        with args.output.open('x', encoding='utf-8') as output:
            json.dump(guide, output, ensure_ascii=False, indent=2)
            output.write('\n')
    except (ImportError, OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(f"Extracted {len(guide['questions'])} timed prompts to {args.output}")


if __name__ == '__main__':
    main()
