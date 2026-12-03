#!/usr/bin/env python3
"""Print the test totals and every skipped test with its reason, grouped one line per reason.

Reads the surefire/failsafe XML reports under the current directory. A skip whose message carries no
cause (a bare assumeTrue(...) / assumeThat(...) / abort()) is explained by the assumption that aborted
it: the source line of the assumption frame in the skip's stack trace when the report has one,
otherwise the assume/abort statements of the test method (searched up the class hierarchy).
"""
import collections
import glob
import os
import re
import xml.etree.ElementTree as ET

GENERIC = re.compile(r'^(org\.opentest4j\.TestAbortedException:?\s*)?(Assumption failed: assumption is not true)?\s*$')
FRAME = re.compile(r'at ([\w.$]+)\.([\w$<>]+)\(([\w$]+\.java):(\d+)\)')
SKIP_FRAME_PREFIXES = ('org.junit', 'org.opentest4j', 'org.assertj', 'java.', 'jdk.', 'sun.', 'org.apache.maven')


def index_sources():
    by_name = collections.defaultdict(list)
    for path in glob.glob('**/src/*/java/**/*.java', recursive=True):
        by_name[os.path.basename(path)[:-5]].append(path)
    return by_name


SOURCES = index_sources()
_cache = {}


def read(path):
    if path not in _cache:
        with open(path, encoding='utf-8', errors='replace') as f:
            _cache[path] = f.read().splitlines()
    return _cache[path]


def find_source(simple, package=None):
    paths = SOURCES.get(simple, [])
    if package:
        rel = package.replace('.', '/') + '/' + simple + '.java'
        for p in paths:
            if p.endswith(rel):
                return p
    return paths[0] if paths else None


def statement(lines, i):
    out = lines[i].strip()
    while not out.rstrip().endswith(';') and i + 1 < len(lines) and len(out) < 300:
        i += 1
        out += ' ' + lines[i].strip()
    return re.sub(r'\s+', ' ', out)


def class_chain(path):
    chain = []
    while path and path not in chain and len(chain) < 8:
        chain.append(path)
        text = '\n'.join(read(path))
        m = re.search(r'class\s+\w+(?:<[^{]*?>)?\s+extends\s+([\w.]+)', text)
        if not m:
            break
        pkg = re.search(r'^package\s+([\w.]+);', text, re.M)
        path = find_source(m.group(1).split('.')[-1], pkg.group(1) if pkg else None)
    return chain


def assume_statements(lines, start=0, stop=None):
    found = []
    for j in range(start, len(lines) if stop is None else stop):
        if re.search(r'\b(assume\w*|abort)\s*\(', lines[j]) and not lines[j].strip().startswith(('import', '//', '*')):
            found.append(statement(lines, j))
    return found


def method_body_assumptions(lines, method):
    pat = re.compile(r'\b[\w<>\[\]]+\s+' + re.escape(method) + r'\s*\(')
    found, seen = [], False
    for i, line in enumerate(lines):
        if not pat.search(line) or line.strip().startswith(('//', '*')):
            continue
        seen = True
        level, started = 0, False
        for j in range(i, min(len(lines), i + 400)):
            level += lines[j].count('{') - lines[j].count('}')
            started = started or '{' in lines[j]
            if started and level <= 0:
                found += assume_statements(lines, i, j + 1)
                break
    return seen, found


def method_assumptions(path, method):
    chain = class_chain(path)
    for k, p in enumerate(chain):
        seen, found = method_body_assumptions(read(p), method)
        if seen:
            if found:
                return list(dict.fromkeys(found))
            helpers = []
            for q in chain:
                helpers += assume_statements(read(q))
            helpers = list(dict.fromkeys(helpers))[:4]
            if helpers:
                return ['aborted in a setup/helper method of the test class; its assumption(s): ' + ' | '.join(helpers)]
            return []
    return []


def explain(classname, name, body):
    for cls, _meth, file_name, line_no in FRAME.findall(body or ''):
        if cls.startswith(SKIP_FRAME_PREFIXES):
            continue
        outer = cls.split('$')[0]
        path = find_source(file_name[:-5], outer.rsplit('.', 1)[0] if '.' in outer else None)
        if path:
            return 'assumption not met at %s:%s: %s' % (file_name, line_no, statement(read(path), int(line_no) - 1))
    outer = classname.split('$')[0]
    simple = outer.split('.')[-1]
    path = find_source(simple, outer.rsplit('.', 1)[0] if '.' in outer else None)
    found = method_assumptions(path, name)
    if found:
        return 'assumption not met (one of): ' + ' | '.join(found)
    return 'aborted by an assumption without a message'


def main():
    files = glob.glob('**/target/surefire-reports/TEST-*.xml', recursive=True)
    files += glob.glob('**/target/failsafe-reports/TEST-*.xml', recursive=True)
    total = failed = errors = skipped = 0
    reasons = collections.defaultdict(set)
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except Exception:
            continue
        for tc in root.iter('testcase'):
            total += 1
            if tc.find('failure') is not None:
                failed += 1
            if tc.find('error') is not None:
                errors += 1
            s = tc.find('skipped')
            if s is None:
                continue
            skipped += 1
            classname = tc.get('classname', '')
            name = re.split(r'[(\[{]', tc.get('name', ''))[0]
            msg = (s.get('message') or '').strip()
            msg = msg.splitlines()[0] if msg else ''
            if GENERIC.match(msg):
                msg = explain(classname, name, s.text)
            msg = msg.replace('org.opentest4j.TestAbortedException: ', '')
            reasons[msg[:300]].add(classname.split('.')[-1] + '#' + name)
    print('=== Skipped tests by reason (one line per reason) ===')
    for msg, tests in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
        names = ', '.join(sorted(tests))
        if len(names) > 600:
            names = names[:600] + ' ...'
        print('SKIPPED [%d] reason: %s -> %s' % (len(tests), msg, names))
    print('=== Test summary: %d report files, tests run: %d, passed: %d, failures: %d, errors: %d, skipped: %d ===' % (
        len(files), total, total - failed - errors - skipped, failed, errors, skipped))


if __name__ == '__main__':
    main()
