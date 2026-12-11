/**
 * Helpers for importing notes from, and exporting notes to, plain-text (.txt)
 * and Markdown (.md) files. Pure functions so they can be unit-tested.
 */

export type NoteFileFormat = 'md' | 'txt';

/** Largest file we will import (the note body is stored as text). */
export const MAX_NOTE_IMPORT_BYTES = 1024 * 1024; // 1 MB

const ACCEPTED_EXTENSIONS = ['txt', 'md', 'markdown'];

export const NOTE_IMPORT_ACCEPT = '.txt,.md,.markdown,text/plain,text/markdown';

export function isAcceptedNoteFile(name: string): boolean {
  const ext = name.split('.').pop()?.toLowerCase() ?? '';
  return name.includes('.') && ACCEPTED_EXTENSIONS.includes(ext);
}

function stripExtension(name: string): string {
  return name.replace(/\.[^.]+$/, '');
}

export interface ParsedNoteFile {
  title: string;
  body: string;
}

/**
 * Turn a file's name and text into a note. For Markdown, a leading `# Heading`
 * becomes the title (and is removed from the body so exporting and re-importing
 * does not duplicate it); otherwise the file name is the title.
 */
export function parseNoteFile(fileName: string, rawText: string): ParsedNoteFile {
  const text = rawText.replace(/^﻿/, '').replace(/\r\n?/g, '\n');
  const fallbackTitle = stripExtension(fileName).trim() || 'Imported note';
  const isMarkdown = /\.(md|markdown)$/i.test(fileName);

  if (isMarkdown) {
    const match = text.match(/^\s*#\s+(.+?)\s*#*\s*(?:\n|$)/);
    if (match) {
      return {
        title: match[1].trim().slice(0, 255),
        body: text.slice(match[0].length).replace(/^\n+/, '').trimEnd(),
      };
    }
  }
  return { title: fallbackTitle.slice(0, 255), body: text.trim() };
}

/** File content for an export. Markdown gets the title as an H1. */
export function buildNoteFile(title: string, body: string, format: NoteFileFormat): string {
  const content = body.replace(/\r\n?/g, '\n').trimEnd();
  return format === 'md' ? `# ${title}\n\n${content}\n` : `${title}\n\n${content}\n`;
}

/** A safe file name (without extension) derived from a note title. */
export function noteFileSlug(title: string): string {
  const slug = title
    .normalize('NFKD')
    .replace(/[^\w\s-]/g, '')
    .trim()
    .replace(/\s+/g, '-')
    .toLowerCase()
    .slice(0, 80);
  return slug || 'note';
}

export function downloadTextFile(fileName: string, content: string, format: NoteFileFormat) {
  const mime = format === 'md' ? 'text/markdown' : 'text/plain';
  const blob = new Blob([content], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
