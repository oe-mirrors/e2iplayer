#!/bin/bash
# Script to generate po files outside of the normal build process
#
# Pre-requisite:
# The following tools must be installed on your system and accessible from path
# find, xgettext, sed (gsed on macOS), msguniq, msgmerge, msgattrib, msgfmt, msginit
#
# Run this script from within the locale folder.
#
# Author: Pr2
# Version: 1.1 - check for the gettext tools up front; drop the dead xml2po.py
#                step; skip the po/mo rewrite when only the POT-Creation-Date
#                header changed (avoids empty git diffs)
#          1.2 - msgmerge --no-fuzzy-matching: no guessed (fuzzy) translations
#          1.3 - only the pot rewrite is skipped on a pure POT-Creation-Date
#                change, new languages and out-of-sync po files are still done;
#                GNU find on Linux (-s -X only on macOS); msgfmt -c checks every
#                po (syntax, format strings, header); _ngettext as a keyword;
#                charset UTF-8 in the final pot
#          1.4 - a failed xgettext / msguniq (or a pot without strings) restores
#                the previous pot and stops before the po files are touched; exit 1
#                when msgfmt -c fails for a po; shell hygiene (quoting, "--",
#                language list from a glob instead of ls, find options as array)
#          1.5 - xgettext reads a file list (one run, its exit status counts); a
#                failed msgmerge counts as failure and skips that po; a failed first
#                run leaves no partial pot; xgettext older than 0.23 does not read
#                _() inside f-strings (the strings would vanish and msgmerge drop
#                their translations): with such f-strings in the code the script
#                stops on an old xgettext (Ubuntu 24.04 has 0.21)
#
# The languages are the folders of this locale folder: a new language needs its
# folder <lang>/LC_MESSAGES/, the script then creates its po.
#
localgsed="sed"
findoptions=()

if [[ "$OSTYPE" == "darwin"* ]]; then
	# Mac OSX
	printf "Script running on Mac OSX [%s]\n" "$OSTYPE"
	findoptions=(-s -X)
	localgsed="gsed"
fi

# fail early with a clear message instead of a cryptic "command not found"
for tool in "$localgsed" xgettext msguniq msgmerge msgattrib msgfmt msginit; do
	if ! command -v "$tool" > /dev/null 2>&1; then
		printf "Error: '%s' not found in PATH - install it first.\n" "$tool" >&2
		exit 1
	fi
done

# xgettext reads _() inside f-strings from 0.23 on; an older one silently loses those strings
xgettext_version=$(xgettext --version | head -n 1 | "$localgsed" -E 's/.* ([0-9]+(\.[0-9]+)+).*/\1/')
if [[ "$(printf '%s\n' 0.23 "$xgettext_version" | sort -V | head -n 1)" != "0.23" ]]; then
	fstrings=$(grep -rIlE --include="*.py" "\bf(\"|')[^\"']*\{[^}]*\b_(ngettext)?\(" .. | head -n 5)
	if [[ -n "$fstrings" ]]; then
		printf "Error: xgettext %s does not read _() inside f-strings (needs 0.23 or newer), used in:\n%s\n" "$xgettext_version" "$fstrings" >&2
		exit 1
	fi
	printf "Note: xgettext %s is older than 0.23 (no f-strings with _() found, so it is fine here).\n" "$xgettext_version"
fi

Plugin=IPTVPlayer
FilePath=/LC_MESSAGES/
printf "Po files update/creation from script starting.\n"
languages=()
for dir in ./*/; do
	[[ -d "$dir" ]] || continue
	dir=${dir%/}
	languages+=("${dir#./}")
done

#
# Arguments to generate the pot and po files are not retrieved from the Makefile.
# So if parameters are changed in Makefile please report the same changes in this script.
#

# keep the current pot around so we can tell a real string change from a
# pure POT-Creation-Date bump once the new one is built
if [[ -f "$Plugin.pot" ]]; then
	cp -- "$Plugin.pot" "$Plugin.pot.bak"
fi

printf "Creating temporary file %s-py.pot\n" "$Plugin"
rm -f -- "$Plugin-py.pot"
# one xgettext run over a file list: "find -exec ... +" may split a long list into
# several runs, each overwriting the output, and hides the exit status
find "${findoptions[@]}" .. -name "*.py" > "$Plugin-py.files"
potok=""
if xgettext --no-wrap -L Python --from-code=UTF-8 -kpgettext:1c,2 -k_ngettext:1,2 --add-comments="TRANSLATORS:" -d "$Plugin" -s -f "$Plugin-py.files" -o "$Plugin-py.pot" && [[ -s "$Plugin-py.pot" ]]; then
	printf "Merging to create: %s.pot\n" "$Plugin"
	if msguniq --no-wrap --no-location -s -o "$Plugin.pot" "$Plugin-py.pot"; then
		"$localgsed" --in-place "$Plugin.pot" --expression=s/CHARSET/UTF-8/
		potok=1
	fi
fi
rm -f -- "$Plugin-py.pot" "$Plugin-py.files"

# a failed xgettext / msguniq leaves the old pot or one without strings: stop
# before the po files are merged with it (an empty pot drops every translation)
if [[ -z "$potok" ]] || ! grep -q '^msgid "..*"' "$Plugin.pot" 2> /dev/null; then
	printf "Error: no new %s.pot (xgettext or msguniq failed) - the po files are not touched.\n" "$Plugin" >&2
	if [[ -f "$Plugin.pot.bak" ]]; then
		mv -- "$Plugin.pot.bak" "$Plugin.pot"
	else
		rm -f -- "$Plugin.pot"  # First run: no partial pot.
	fi
	exit 1
fi

# if nothing but the auto-generated POT-Creation-Date line differs from the
# previous pot, keep the previous one (no empty git diff); the languages are
# still processed: a new language folder gets its .po, an out-of-sync .po is merged
# (msgmerge -U leaves an unchanged po alone, msgfmt writes the same mo again)
if [[ -f "$Plugin.pot.bak" ]]; then
	grep -v '^"POT-Creation-Date:' "$Plugin.pot" > "$Plugin.pot.new"
	grep -v '^"POT-Creation-Date:' "$Plugin.pot.bak" > "$Plugin.pot.old"
	if diff -q "$Plugin.pot.old" "$Plugin.pot.new" > /dev/null; then
		printf "No string changes (only POT-Creation-Date) - keeping the pot as it is.\n"
		mv -- "$Plugin.pot.bak" "$Plugin.pot"
	fi
	rm -f -- "$Plugin.pot.bak" "$Plugin.pot.old" "$Plugin.pot.new"
fi

failed=""
for lang in "${languages[@]}"; do
	po="./$lang$FilePath$Plugin.po"
	mo="./$lang$FilePath$Plugin.mo"
	if [[ -f "$po" ]]; then
		printf "Updating existing translation file %s.po\n" "$lang"
		if ! msgmerge --backup=none --no-wrap --no-fuzzy-matching -s -U "$po" "$Plugin.pot"; then
			printf "Error: msgmerge failed for %s\n" "$po" >&2
			failed=1
			continue
		fi
		touch -- "$po"
		msgattrib --no-wrap --no-obsolete "$po" -o "$po"
	else
		mkdir -p -- "./$lang$FilePath"
		printf "New file created: %s, please add it to github before commit\n" "$po"
		msginit -l "$lang" -o "$po" -i "$Plugin.pot" --no-translator
	fi
	if ! msgfmt -c -o "$mo" "$po"; then
		printf "Error: msgfmt -c failed for %s\n" "$po" >&2
		failed=1
	fi
done

if [[ -n "$failed" ]]; then
	exit 1
fi
printf "Po files update/creation from script finished!\n"
