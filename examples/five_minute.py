"""Create or inspect a disposable checkpoint with installed BioDataLedger."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sysconfig

from biodataledger import ProjectBundle


def create(root):
    root.mkdir()  # Refuse to overwrite any existing project.
    (root / 'input.csv').write_text('sample,value\nS1,2\nS2,4\n', encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('checkpoint_producer.py'), root / 'analysis.py')
    project = ProjectBundle.create('Synthetic checkpoint', root, purpose='Recover evidence after a restart')
    source = project.register_data('input.csv', 'input', hash=True)
    analysis = project.register_analysis('Sum synthetic values', [source], code='analysis.py')
    receipt = project.run_analysis(analysis, 'calculate', [
        {'path': 'table-v1.csv', 'kind': 'result'},
        {'path': 'figure.svg', 'kind': 'figure', 'type': 'summary'}])
    table, figure = [item['record_ref'] for item in receipt['outputs']]
    figure = project.update_record(figure, {'figure_sources': {
        'rendering_inputs': [table], 'relationship': 'declared'}}, 'Record the table used for this display')
    # A later table revision must not redirect the saved figure's earlier link.
    (root / 'table-v2.csv').write_text('metric,value\ntotal,99\n', encoding='utf-8')
    project.register_result('table-v2.csv', receipt['run_ref'], ref=table, hash=True)
    project.save(next_task='Review the saved total of 6 before changing the display.', refs=[figure, source])
    return {'project': str(root), 'saved_figure': figure, 'saved_table': table,
            'next': 'Exit this process, then run the resume command in the guide.'}


def resume(root):
    launcher = str(Path(sysconfig.get_path('scripts')) / 'bdl-resume')
    report = json.loads(subprocess.check_output([launcher, '--figure-table', str(root)], text=True))
    project = ProjectBundle.open(root)
    table = report['figure_table']
    source = next(item['ref'] for item in report['citations'] if item['mention'].startswith('DATA-'))
    handoff = project.inspect_handoff(source, table['table_ref'])
    code = project.read_figure_source(table['figure_ref'])
    assert table['table_ref']['revision'] == 1
    assert table['inline_csv']['text'] == 'metric,value\ntotal,6\n'
    assert handoff['input']['status'] == handoff['output']['status'] == 'verified'
    assert handoff['execution_evidence']['status'] == 'succeeded'
    assert handoff['execution_evidence']['input_consumption'] == 'unknown'
    assert b'def calculate' in code['content']
    report['handoff'] = handoff
    report['retained_producer_source'] = code['content'].decode('utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['create', 'resume'])
    parser.add_argument('project', type=Path, help='new directory for create; saved root for resume')
    args = parser.parse_args()
    print(json.dumps((create if args.mode == 'create' else resume)(args.project.resolve()), indent=2))


if __name__ == '__main__':
    main()
