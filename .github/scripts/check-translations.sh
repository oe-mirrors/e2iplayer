#!/bin/bash
# Checks IPTVPlayer/locale without changing the tree (run from the repository root
# with the gettext tools in PATH):
#   1. every language folder has LC_MESSAGES/IPTVPlayer.po and IPTVPlayer.mo
#   2. msgfmt -c on every .po (syntax, format strings, header)
#   3. every committed .mo holds what its .po gives (the .po was changed and
#      the .mo not rebuilt, or the other way round)
#   4. IPTVPlayer.pot up to date with the _() strings of the Python files
#      (xgettext as in updateallpo.sh, POT-Creation-Date ignored)
#   5. every .po has exactly the msgids of the .pot
# 1-3 are errors. 4 and 5 are warnings: new _() strings come in English first,
# the .pot and .po files follow with the "Update translation templates"
# workflow (translations.yml) or updateallpo.sh. Fuzzy entries are warnings too.
# Errors: exit 1. Output uses GitHub annotations when GITHUB_ACTIONS is set.

set -u
export LC_ALL=C
cd IPTVPlayer/locale || exit 1
rc=0
Plugin=IPTVPlayer

err() {
	if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "::error file=IPTVPlayer/locale/$1::$2"; else echo "ERROR IPTVPlayer/locale/$1: $2"; fi
	rc=1
}
warn() {
	if [ -n "${GITHUB_ACTIONS:-}" ]; then echo "::warning file=IPTVPlayer/locale/$1::$2"; else echo "WARNING IPTVPlayer/locale/$1: $2"; fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

languages=$(ls -d ./*/ | sed 's/\/$//g; s/.*\///g')

for l in $languages; do
	po=$l/LC_MESSAGES/$Plugin.po
	mo=$l/LC_MESSAGES/$Plugin.mo
	# 1. files of the language
	if [ ! -f "$po" ]; then
		err "$l" "language folder without LC_MESSAGES/$Plugin.po"
		continue
	fi
	[ -f "$mo" ] || err "$po" "no $Plugin.mo next to it (run updateallpo.sh)"

	# 2. msgfmt -c, statistics
	if ! out=$(msgfmt -c --statistics -o "$tmp/new.mo" "$po" 2>&1); then
		err "$po" "msgfmt -c failed: $(echo "$out" | head -3 | tr '\n' ' ')"
		continue
	fi
	echo "$l: $out"
	case "$out" in *fuzzy*) warn "$po" "fuzzy entries (not used at runtime): $out";; esac

	# 3. .mo matches the .po (compared by content: another gettext version may
	# write the same catalog with other bytes)
	if [ -f "$mo" ]; then
		msgunfmt --no-wrap -s "$mo" > "$tmp/old.txt" 2>/dev/null
		msgunfmt --no-wrap -s "$tmp/new.mo" > "$tmp/new.txt" 2>/dev/null
		if ! cmp -s "$tmp/old.txt" "$tmp/new.txt"; then
			err "$mo" "does not match $Plugin.po: rebuild it (msgfmt -o $mo $po, or run updateallpo.sh)"
		fi
	fi
done

# 4. pot up to date (same xgettext call as updateallpo.sh)
find .. -name "*.py" -exec xgettext --no-wrap -L Python --from-code=UTF-8 -kpgettext:1c,2 -k_ngettext:1,2 \
	--add-comments="TRANSLATORS:" -d $Plugin -s -o "$tmp/py.pot" {} + 2> "$tmp/xgettext.log"
msguniq --no-wrap --no-location -s -o "$tmp/new.pot" "$tmp/py.pot"
sed -i 's/CHARSET/UTF-8/' "$tmp/new.pot"
grep -v '^"POT-Creation-Date:' "$tmp/new.pot" > "$tmp/new.cmp"
grep -v '^"POT-Creation-Date:' $Plugin.pot > "$tmp/old.cmp"
if ! diff -u "$tmp/old.cmp" "$tmp/new.cmp" > "$tmp/pot.diff"; then
	n=$(grep -c '^+msgid "' "$tmp/pot.diff" || true)
	o=$(grep -c '^-msgid "' "$tmp/pot.diff" || true)
	warn $Plugin.pot "not up to date with the _() strings ($n new, $o gone): the translation-templates workflow or updateallpo.sh brings them in"
	head -40 "$tmp/pot.diff"
fi

# 5. po msgids == pot msgids
for l in $languages; do
	po=$l/LC_MESSAGES/$Plugin.po
	[ -f "$po" ] || continue
	n=$(msgcomm --no-wrap --less-than=2 -u $Plugin.pot "$po" 2>/dev/null | grep -c '^msgid "' || true)
	# msgcomm prints nothing for equal sets, else the header (msgid "") plus
	# the differing entries
	if [ "$n" != 0 ]; then
		warn "$po" "$((n - 1)) msgid(s) differ from $Plugin.pot: run updateallpo.sh"
	fi
done

[ "$rc" = 0 ] && echo "translations OK"
exit $rc
