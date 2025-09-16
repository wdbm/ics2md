#!/usr/bin/env python3
"""
################################################################################
#                                                                              #
# ics2md                                                                       #
#                                                                              #
################################################################################
#                                                                              #
# LICENCE INFORMATION                                                          #
#                                                                              #
# This program converts an ICS calendar file to a Markdown summary.            #
#                                                                              #
# copyright (C) 2025 Will Breaden Madden, wbm@protonmail.ch                    #
#                                                                              #
# This software is released under the terms of the GNU General Public License  #
# version 3 (GPLv3).                                                           #
#                                                                              #
# This program is free software: you can redistribute it and/or modify it      #
# under the terms of the GNU General Public License as published by the Free   #
# Software Foundation, either version 3 of the License, or (at your option)    #
# any later version.                                                           #
#                                                                              #
# This program is distributed in the hope that it will be useful, but WITHOUT  #
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or        #
# FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for     #
# more details.                                                                #
#                                                                              #
# For a copy of the GNU General Public License, see                            #
# <http://www.gnu.org/licenses>.                                               #
#                                                                              #
################################################################################

usage:
    ics2md.py <ics>... [-o OUTPUT]
    ics2md.py (-h | --help)
    ics2md.py --version

options:
    -o OUTPUT --output OUTPUT    Write Markdown to this path. Default to stdout.
    -h --help                    Show this screen.
    --version                    Show version.
"""

from docopt import docopt
from __future__ import annotations

import collections
from dataclasses import dataclass
import pathlib
import re
import sys
from typing import Dict, Iterable, List, Optional, Tuple


__version__ = "2025-09-16T1354Z"


@dataclass
class Event:
    dt_raw: str
    date: str
    time_hhmm: str
    has_z: bool
    summary: str
    url: Optional[str]
    description: str
    location: Optional[str]
    uid: Optional[str]


def unfold_ics(text: str) -> str:
    """
    Unfold ICS lines: remove CRLF (or LF) followed by a single space or
    tab, as per RFC 5545 section 3.1.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    out: List[str] = []
    for line in lines:
        if line.startswith(" ") or line.startswith("\t"):
            if out:
                out[-1] += line[1:]
            else:
                out.append(line.lstrip(" \t"))
        else:
            out.append(line)
    return "\n".join(out)


def ical_unescape(value: str) -> str:
    """
    Unescape iCalendar text, as per RFC 5545 section 3.3.11.
    Handles: \\n, \\, \, and \; .
    """
    def repl(m: re.Match) -> str:
        ch = m.group(0)[1]
        return {"n": "\n", ",": ",", ";": ";", "\\": "\\"}[ch]
    return re.sub(r"\\[n,;\\]", repl, value)


def parse_properties(block: str) -> Dict[str, str]:
    """
    Parse a VEVENT block into a dict of properties. The first occurrence
    only of a property is retained.
    """
    props: Dict[str, str] = {}
    for line in block.split("\n"):
        if not line or line.startswith("BEGIN") or line.startswith("END"):
            continue
        if ":" not in line:
            continue
        head, value = line.split(":", 1)
        name = head.split(";", 1)[0].strip().upper()
        if name not in props:
            props[name] = value.strip()
    return props


_dt_re = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?)?$")


def parse_dt(dtstr: str) -> Tuple[str, str, bool]:
    """
    Parse DTSTART/DTEND in forms:
      YYYYMMDD
      YYYYMMDDTHHMM
      YYYYMMDDTHHMMSS
    Optional trailing 'Z'.
    Returns (YYYY-MM-DD, HHMM, has_z).
    """
    has_z = dtstr.endswith("Z")
    core = dtstr[:-1] if has_z else dtstr
    m = _dt_re.match(core)
    if not m:
        raise ValueError(f"Unrecognised date-time format: {dtstr}")
    y, mo, d, hh, mm, _ss = m.groups()
    date = f"{y}-{mo}-{d}"
    time_hhmm = f"{hh}{mm}" if hh is not None else "0000"
    return date, time_hhmm, has_z


_bracket_note_re = re.compile(r"\s*\[[^\]]*\]\s*$")


def clean_summary(raw: str) -> str:
    """Remove trailing bracketed notes and normalise spaces."""
    s = _bracket_note_re.sub("", raw)
    return " ".join(s.split())


_url_re = re.compile(r"https?://\S+")


def first_url_in(text: str) -> Optional[str]:
    m = _url_re.search(text)
    if not m:
        return None
    url = m.group(0).rstrip(")>.]")
    if url.endswith("/"):
        url = url[:-1]
    return url


def extract_speakers(description: str) -> Optional[str]:
    """
    Extract a 'Speakers:' line from DESCRIPTION. Continue onto
    following lines until a blank line or a line starting with 'http'.
    """
    if not description:
        return None
    lines = description.splitlines()
    acc: List[str] = []
    collecting = False
    for line in lines:
        s = line.strip()
        if not collecting:
            if s.lower().startswith("speakers:"):
                acc.append(s[len("Speakers:"):].strip())
                collecting = True
        else:
            if not s or s.lower().startswith("http"):
                break
            acc.append(s)
    if not acc:
        return None
    return re.sub(r"\s+", " ", " ".join(acc)).strip(" ,;")


def parse_events(ics_text: str) -> List[Event]:
    txt = unfold_ics(ics_text)
    blocks: List[str] = []
    current: List[str] = []
    in_event = False
    for line in txt.split("\n"):
        if line.strip() == "BEGIN:VEVENT":
            in_event = True
            current = [line]
            continue
        if in_event:
            current.append(line)
            if line.strip() == "END:VEVENT":
                blocks.append("\n".join(current))
                in_event = False
    events: List[Event] = []
    for b in blocks:
        props = parse_properties(b)
        raw_summary = ical_unescape(props.get("SUMMARY", ""))
        summary = clean_summary(raw_summary)
        dtstart_raw = props.get("DTSTART", "")
        if not dtstart_raw:
            continue
        try:
            date, time_hhmm, has_z = parse_dt(dtstart_raw)
        except ValueError:
            continue
        desc_raw = ical_unescape(props.get("DESCRIPTION", ""))
        url_prop = props.get("URL")
        url = url_prop.strip() if url_prop else first_url_in(desc_raw)
        location = ical_unescape(props.get("LOCATION", "")) if props.get("LOCATION") else None
        uid = props.get("UID")
        events.append(Event(
            dt_raw=dtstart_raw,
            date=date,
            time_hhmm=time_hhmm,
            has_z=has_z,
            summary=summary,
            url=url,
            description=desc_raw,
            location=location,
            uid=uid
        ))
    events.sort(key=lambda e: (e.date, e.time_hhmm, e.summary.lower()))
    return events


def format_events_markdown(events: Iterable[Event]) -> str:
    by_date = collections.defaultdict(list)  # type: Dict[str, List[Event]]
    for ev in events:
        by_date[ev.date].append(ev)
    out: List[str] = []
    for date in sorted(by_date.keys()):
        out.append(f"# {date}")
        out.append("")
        for ev in by_date[date]:
            iso_time = f"{ev.date}T{ev.time_hhmm}{'Z' if ev.has_z else ''}"
            out.append(f"## {iso_time} presentation: {ev.summary}")
            out.append("")
            if ev.url:
                out.append(f"- <{ev.url}>")
            speakers = extract_speakers(ev.description)
            if speakers:
                out.append(f"- speakers: {speakers}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    args = docopt(__doc__, argv=argv, version=__version__)

    texts: List[str] = []
    for item in args["<ics>"]:
        if item == "-":
            texts.append(sys.stdin.read())
        else:
            path = pathlib.Path(item)
            if not path.exists():
                sys.stderr.write(f"Warning: {path} does not exist; skipping.\n")
                continue
            texts.append(path.read_text(encoding="utf-8"))

    if not texts:
        sys.stderr.write("No input read. Exiting.\n")
        return 1

    events: List[Event] = []
    for txt in texts:
        events.extend(parse_events(txt))

    md = format_events_markdown(events)

    out = args["--output"]
    if out:
        pathlib.Path(out).write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
