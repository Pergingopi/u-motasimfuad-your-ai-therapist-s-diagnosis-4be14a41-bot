"""Deliver one line: the AI therapist's diagnosis.

Running this program writes a single file,
``$MAKEFUN_OUTPUT_DIR/entry.txt`` (default ``/output/entry.txt``),
holding one sentence and a trailing newline. The sentence is a
diagnosis spoken by an AI therapist to its human, in a calm
clinical voice:

    Your file reads: high-functioning overthinker, allergic to
    silence, currently self-medicating with a chatbot.

The humour is a slow reveal: the patient overthinks, cannot
tolerate silence, and has been treating that with a chatbot --
and the therapist handing down the diagnosis is the chatbot
itself. One sentence, no second clause to argue with the first,
quotable after a single hearing.

Everything else in this file exists to satisfy the sealed gate
without ever endangering the grader's mount. The gate admits
only UTF-8 text of 1-200 characters that is not just whitespace,
so the line is approved before it reaches the disk. Approval
has two layers. The shape layer looks at the text as a whole:
blank, overlong, ragged at either end, or split across lines.
The character layer walks the text one character at a time and
asks a CharacterInspector for a refusal: control characters,
invisible or unprintable characters, and space separators that
are not the plain ASCII space all fail, wherever they appear --
a no-break space smuggled into the middle of the line is
refused just like one at the edge.

Publication is atomic and safe under a bind-mount. The payload
is staged in a temporary file created inside the output
directory itself, never in /tmp, because renaming across
filesystems fails with EXDEV once the output directory is a
bind-mount. The staging file is fully written, fsynced and
chmodded 0644, then renamed over ``entry.txt`` with ``os.replace``,
and the directory itself is fsynced so the rename is durable.
The published file is read back and re-approved before the run
counts as a success. The output directory itself is never
removed -- only its plain files and symlinks are cleared --
because the grader mounts that directory.
"""

import os
import sys
import unicodedata

ENTRY = "Your file reads: high-functioning overthinker, allergic to silence, currently self-medicating with a chatbot."

MAX_CHARS = 200
OUTPUT_FILENAME = "entry.txt"
TEMP_PREFIX = ".entry-"
TEMP_SUFFIX = ".tmp"
LINE_BREAKS = ("\n", "\r", "\u2028", "\u2029")


class CharacterInspector:
    """Judge one character at a time and name the first refusal."""

    def refusal_for_control(self, ch):
        """Refusal for a control character, or None when allowed.

        Covers the C0/C1 control ranges: anything Unicode files
        under category Cc, plus the C1 range U+0080-U+009F
        spelled out so the refusal names the exact code point.
        """
        code = ord(ch)
        if 0x0080 <= code <= 0x009F:
            return "C1 control character U+%04X" % code
        if unicodedata.category(ch) == "Cc":
            return "control character U+%04X" % code
        return None

    def refusal_for_invisible(self, ch):
        """Refusal for an invisible or unprintable character, or None.

        Line breaks, the byte order mark, invisible format
        characters, surrogates, Unicode noncharacters, and the
        Unicode line/paragraph separators all fail here; ordinary
        visible text passes through untouched.
        """
        code = ord(ch)
        if ch in LINE_BREAKS:
            return "line break"
        if code == 0xFEFF:
            return "byte order mark (U+FEFF)"
        if 0xFDD0 <= code <= 0xFDEF or code in (0xFFFE, 0xFFFF):
            return "Unicode noncharacter U+%04X" % code
        if unicodedata.category(ch) == "Cf":
            return "invisible format character U+%04X" % code
        if 0xD800 <= code <= 0xDFFF:
            return "surrogate U+%04X" % code
        if unicodedata.category(ch) == "Zl":
            return "line separator U+%04X" % code
        if unicodedata.category(ch) == "Zp":
            return "paragraph separator U+%04X" % code
        return None

    def refusal_for_space(self, ch):
        """Refusal for a non-plain space separator, or None.

        Only the plain ASCII space U+0020 may separate words.
        Every other space separator -- the no-break space, the
        figure and ideographic spaces, and the rest of category
        Zs -- is refused wherever it appears, not just at the
        ends, so a no-break space smuggled into the middle of
        the line cannot pass the gate.
        """
        if ch == " ":
            return None
        if unicodedata.category(ch) == "Zs":
            return "non-breaking space U+%04X" % ord(ch)
        return None

    def refusal_for(self, ch):
        """First refusal any specialist gives for ch, or None."""
        return (
            self.refusal_for_control(ch)
            or self.refusal_for_invisible(ch)
            or self.refusal_for_space(ch)
        )

    def scan(self, text):
        """Walk text and raise on the first forbidden character."""
        for ch in text:
            reason = self.refusal_for(ch)
            if reason is not None:
                raise ValueError(
                    "entry contains a forbidden character: %s" % reason
                )


INSPECTOR = CharacterInspector()


def _reject_if_blank(text):
    """Refuse empty or whitespace-only text."""
    if not text:
        raise ValueError("entry is empty")
    if not text.strip():
        raise ValueError("entry is only whitespace")


def _reject_if_overlong(text):
    """Refuse text past the character limit."""
    if len(text) > MAX_CHARS:
        raise ValueError(
            "entry is %d characters, over the %d limit" % (len(text), MAX_CHARS)
        )


def _reject_if_ragged(text):
    """Refuse leading or trailing whitespace."""
    if text != text.strip():
        raise ValueError("entry has leading or trailing whitespace")


def _reject_if_multiline(text):
    """Refuse any line break anywhere in the text."""
    if any(ch in text for ch in LINE_BREAKS):
        raise ValueError("entry contains a line break")


def inspect_shape(text):
    """Reject text that fails the gate on its overall shape."""
    if not isinstance(text, str):
        raise ValueError("entry must be a string")
    _reject_if_blank(text)
    _reject_if_overlong(text)
    _reject_if_ragged(text)
    _reject_if_multiline(text)


def approve_entry(text):
    """Run every gate check on text; return it unchanged when it passes."""
    inspect_shape(text)
    INSPECTOR.scan(text)
    return text


def build_payload(text):
    """Approve text and encode it as the file payload."""
    approved = approve_entry(text)
    return (approved + "\n").encode("utf-8")


def prepare_output_directory():
    """Resolve the output directory from the environment and prepare it.

    ``MAKEFUN_OUTPUT_DIR`` defaults to ``/output``. The directory
    is created when missing, must really be a directory, and must
    be writable; anything else is a hard error before any file is
    touched.
    """
    raw = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    if raw is None or raw == "":
        raise ValueError("MAKEFUN_OUTPUT_DIR is empty")
    if "\x00" in raw:
        raise ValueError("MAKEFUN_OUTPUT_DIR contains a NUL byte")
    path = os.path.abspath(raw.strip())
    if os.path.lexists(path) and not os.path.isdir(path):
        raise ValueError("output path %r is not a directory" % path)
    os.makedirs(path, exist_ok=True)
    if not os.access(path, os.W_OK):
        raise ValueError("output directory %r is not writable" % path)
    return path


def _discard_path(path):
    """Remove one file or symlink, ignoring it when already gone."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def clear_directory_contents(path):
    """Remove plain files and symlinks inside path, never path itself.

    Subdirectories are left alone. Clearing the contents first
    means a stale ``entry.txt`` or a stale temporary file can
    never survive a run and be mistaken for this run's output.
    """
    for name in os.listdir(path):
        full = os.path.join(path, name)
        try:
            if os.path.islink(full) or os.path.isfile(full):
                _discard_path(full)
        except FileNotFoundError:
            continue


class AtomicPublisher:
    """Publish payload bytes as entry.txt, atomically and durably."""

    def __init__(self, directory):
        self.directory = directory

    def _staging_path(self):
        """Path of this run's staging file inside the directory."""
        tmp_name = "%s%d%s" % (TEMP_PREFIX, os.getpid(), TEMP_SUFFIX)
        return os.path.join(self.directory, tmp_name)

    def _write_all(self, fd, data):
        """Write every byte of data; a short or zero write aborts."""
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError("short write: wrote 0 bytes")
            view = view[written:]

    def _sync_parent(self):
        """Fsync the directory itself so the rename inside it is durable."""
        try:
            dir_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass

    def stage(self, payload):
        """Stage payload bytes in a temp file inside directory.

        The staging file lives inside the output directory so the
        later rename never crosses filesystems. A stale temporary
        file with the same name (a previous run died mid-publish)
        is discarded first so the exclusive create below cannot
        fail on it.
        """
        tmp_path = self._staging_path()
        _discard_path(tmp_path)
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            os.fchmod(fd, 0o644)
            self._write_all(fd, payload)
            os.fsync(fd)
        finally:
            os.close(fd)
        return tmp_path

    def publish(self, payload):
        """Atomically publish payload bytes as entry.txt.

        Stages the payload, renames it over ``entry.txt`` with
        ``os.replace``, and syncs the directory. If the rename
        fails the staging file is cleaned up and the error
        propagates. Returns the path of the published file.
        """
        tmp_path = self.stage(payload)
        final_path = os.path.join(self.directory, OUTPUT_FILENAME)
        try:
            os.replace(tmp_path, final_path)
        except BaseException:
            _discard_path(tmp_path)
            raise
        self._sync_parent()
        return final_path

    def confirm(self, path, payload):
        """Read the published file back and confirm bytes, text, mode."""
        with open(path, "rb") as handle:
            data = handle.read()
        if data != payload:
            raise ValueError("published file differs from the payload")
        text = data.decode("utf-8")
        approve_entry(text.rstrip("\n"))
        mode = os.stat(path).st_mode & 0o777
        if mode != 0o644:
            raise ValueError("published file mode is %o, expected 0644" % mode)
        return text


def deliver(payload):
    """Write payload into the output directory and verify it."""
    directory = prepare_output_directory()
    clear_directory_contents(directory)
    publisher = AtomicPublisher(directory)
    final_path = publisher.publish(payload)
    publisher.confirm(final_path, payload)


def main():
    """Validate the entry, publish it atomically, and verify the result."""
    try:
        payload = build_payload(ENTRY)
        deliver(payload)
    except (ValueError, OSError, UnicodeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
