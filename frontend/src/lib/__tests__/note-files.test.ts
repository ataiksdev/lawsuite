import { describe, expect, it } from 'vitest';

import { buildNoteFile, isAcceptedNoteFile, noteFileSlug, parseNoteFile } from '../note-files';

describe('parseNoteFile', () => {
  it('uses a leading markdown H1 as the title and removes it from the body', () => {
    expect(parseNoteFile('x.md', '# Case memo\n\nFirst line\nSecond')).toEqual({
      title: 'Case memo',
      body: 'First line\nSecond',
    });
  });

  it('falls back to the file name when there is no heading', () => {
    expect(parseNoteFile('meeting-notes.md', 'Just text')).toEqual({ title: 'meeting-notes', body: 'Just text' });
  });

  it('does not treat a # line in a .txt file as a title', () => {
    expect(parseNoteFile('a.txt', '# not a title\nbody').title).toBe('a');
  });

  it('normalises CRLF and strips a BOM', () => {
    expect(parseNoteFile('a.txt', '﻿one\r\ntwo').body).toBe('one\ntwo');
  });
});

describe('buildNoteFile', () => {
  it('round-trips through parseNoteFile for markdown', () => {
    const file = buildNoteFile('Case memo', 'Line 1\n\nLine 2', 'md');
    expect(parseNoteFile('case-memo.md', file)).toEqual({ title: 'Case memo', body: 'Line 1\n\nLine 2' });
  });

  it('writes the title as plain first line for txt', () => {
    expect(buildNoteFile('T', 'B', 'txt')).toBe('T\n\nB\n');
  });
});

describe('helpers', () => {
  it('accepts only txt/md/markdown', () => {
    expect(isAcceptedNoteFile('a.TXT')).toBe(true);
    expect(isAcceptedNoteFile('a.md')).toBe(true);
    expect(isAcceptedNoteFile('a.pdf')).toBe(false);
    expect(isAcceptedNoteFile('md')).toBe(false);
  });

  it('builds a safe slug', () => {
    expect(noteFileSlug('Re: Smith / Jones — hearing?')).toBe('re-smith-jones-hearing');
    expect(noteFileSlug('???')).toBe('note');
  });
});
