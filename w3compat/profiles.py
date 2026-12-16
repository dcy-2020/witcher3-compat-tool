"""Rebuild a normalized ancestor from local lines. No source text in the index."""
from functools import lru_cache
from importlib import resources
import json

from .rebase import normal
from .scan import digest
from .script import ScriptError, decode, pair_delimiters, tokenize

VERSIONS = ("4.04", "5.00b", "5.00c", "5.01")

# An installed peer adds a state even when the vanilla class is unchanged.
BOLT = "game/projectile/playerboltprojectile.ws"
STATE_PEER = "local/spells_execs/lukatiel_sword_ring.ws"
PEER_HASH = "7b35834c7fb04f280cebcfe00b9ec497c09af589ff7b2296b6a190d8d153ede7"
CLASS_HASH = "71507bd06c76d10c4110d18742cd206612bc8ca75e71c045e033653e26bb6801"
VANILLA_HASH = "843f5ae6c390a3702bafe3134e804c631e62e8aee37c31cb09625978c2e90845"
PATCHED_HASH = "d29233f2276f9ce0dd821926ae24d5dd8af77cf4b874da96bdf76810256f0367"


def has_state_peer(scripts, read):
    peers = [(path, state) for _, key, path, state in scripts if key == STATE_PEER]
    return len(peers) == 1 and peers[0][1] == "selected" and digest(read(peers[0][0])) == PEER_HASH


def state_bridge(key, data, native_hash, peer):
    if not peer or key != BOLT or digest(data) != CLASS_HASH or native_hash != VANILLA_HASH:
        return None
    anchor = b"class W3BoltProjectile extends W3ArrowProjectile"
    result = data.replace(anchor, b"statemachine " + anchor)
    if data.count(anchor) != 1 or digest(result) != PATCHED_HASH:
        raise ScriptError("State bridge verification failed")
    return dict(status="candidate", rule="state_bridge", peer=STATE_PEER), result, None


@lru_cache(maxsize=1)
def index():
    return json.loads(resources.files("w3compat").joinpath("fingerprints.json").read_bytes())


def normalized(raw):
    return normal(decode(raw)[0]).encode()


def reconstruct(item, target, copies):
    """Use only exact local line matches, then validate the complete normalized file."""
    current, expected, delta = item
    new = normalized(target)
    if digest(new) != current:
        return None
    base = new.split(b"\n")[:-1]
    needed = {h for _, _, lines in delta for h in lines}
    found = {}
    for raw in (target, *copies):
        try:
            lines = normalized(raw).split(b"\n")[:-1]
        except ValueError:
            continue
        for line in set(lines):
            h = digest(line)
            if h in needed:
                found[h] = line
        if found.keys() == needed:
            break
    if found.keys() != needed:
        return None
    for start, stop, hashes in reversed(delta):
        base[start:stop] = [found[h] for h in hashes]
    result = b"\n".join(base) + b"\n"
    return result if digest(result) == expected else None


def profile_data(version, target, jobs, native, read):
    """Only read paths from the scanned installation. Never open names from the catalog."""
    if version not in VERSIONS or target["version"] != "5.02":
        raise ValueError("Local recovery requires a listed source version and an exact 5.02 target")
    table = index()["bases"][version]
    sources = {}
    for _, key, path, _ in jobs:
        if key in native:
            sources.setdefault(key, []).append(path)
    old = {}
    for key, paths in sources.items():
        if key not in table:
            continue
        try:
            data = reconstruct(table[key], read(native[key]), [read(p) for p in paths])
        except (ScriptError, UnicodeError):
            continue
        if data is not None:
            old[key] = data
    return old


def _recipe(entry, key, data, target):
    path, new_hash, result_hash, encoding, plan, *fragments = entry
    if key != path or (digest(normalized(target)) if target else None) != new_hash:
        return None
    original = data.decode("cp1252") if encoding == "cp1252" else decode(data)[0]
    lines = [normalized(target).decode().split("\n")[:-1] if target else [], normal(original).split("\n")[:-1]]
    # Fragments are slices of the local inputs and small integration identifiers.
    # Their positions are usable only with matching source and destination hashes.
    def piece(token):
        if isinstance(token, str):
            return token
        source, pos, start, end = token
        return lines[source][pos][start:end]
    if fragments:
        lines.append(["".join(map(piece, sequence)) for sequence in fragments[0]])
    merged = []
    for source, start, count in plan:
        merged.extend(lines[source][start:start + count])
    text = "\n".join(merged) + "\n"
    if digest(text.encode()) != result_hash:
        raise ScriptError("Historical resolution hash check failed")
    pair_delimiters(tokenize(text))
    eol = "\r\n" if "\r\n" in original else "\n"
    enc, bom = ("utf-8", b"") if encoding == "cp1252" else decode(data)[1:]
    return bom + text.replace("\n", eol).encode(enc)


# Hand-authored integrations. The byte checks cover the exact input, target and result.
MEDITATION = {
    "119eff354c285573cb3d990eb926eb6d8a66cda2ae1e785c621012c0e3c1b71d": (
        "game/gui/menus/meditationclockmenu.ws",
        "c5bf321e59f69265b8f9f74d20cd41fccdec2874189f6f0f03a905c7c635dd13",
        "a984c79fb5fa0566018b1fc0e866c7d16e4460768bcce744e7c262d63a688ac1",
        b'OnPlaySoundEvent( "gui_meditation_start" );\r\n',
        b'\t\t\t\tif (m_commonMenuRef && m_commonMenuRef == theGame.GetGuiManager().GetCommonMenu())\r\n'
        b'\t\t\t\t\tm_commonMenuRef.SignalMeditationStarted();\r\n'),
    "bc7c95c5dcb7e781977f98c5e2dc7321a75021cd8b5af3192e9fa395721cef8b": (
        "game/player/states/meditation/meditation.ws",
        "da70cdcbb049cad0d29efdb5574476e3487bbdab0c58f1ce543d7b1e7491dac2",
        "fe06a5708fe232aad46db8ca16499328c67ea22e40b8175b7b94dbf28e39eed8",
        b"super.OnLeaveState( nextStateName );\r\n",
        b"\t\tif (nextStateName != 'MeditationWaiting' && !GetFMeditationConfig().BeSilent())\r\n"
        b'\t\t\ttheSound.SoundEvent("gui_meditation_close");\r\n'),
    "d82df8cd930377c0eaa468f2eacf16f45161a44d9982751e34a89e3e8e5eefb2": (
        "game/player/states/meditation/meditationwaiting.ws",
        "65dbb1084ab1cb67f332937040f8db3f36879ea4c3d9f6ef6908501524d6b6b4", None, None, None),
}


def historical(key, data, target, native_hashes):
    ident = digest(data)
    if target and ident in MEDITATION:
        path, target_hash, expected, anchor, insertion = MEDITATION[ident]
        if path != key or digest(target) != target_hash:
            return None
        if anchor is None:
            return dict(status="reviewed_keep", rule="meditation_existing_speed"), None, None
        result = data.replace(anchor, anchor + insertion)
        if data.count(anchor) != 1 or digest(result) != expected:
            raise ScriptError("Meditation adapter output mismatch")
        pair_delimiters(tokenize(decode(result)[0]))
        return dict(status="candidate", rule="meditation_502"), result, None
    if not target and ident in index()["imports"]:
        path, provider, expected = index()["imports"][ident]
        if key == path and native_hashes.get(provider) == expected:
            return (dict(status="candidate", rule="native_import_provider", provider=provider),
                    b"// Original declarations are already supplied by 5.02 in " + provider.encode() + b".\n", None)
    entry = index()["recipes" if target else "custom"].get(ident)
    if entry:
        result = _recipe(entry, key, data, target)
        if result and result != data:
            rule = "verified_local_splice" if target else "custom_adapter"
            if target and entry[1] == entry[2]:
                rule = "superseded_override"
            return dict(status="candidate", rule=rule), result, None
    return None
