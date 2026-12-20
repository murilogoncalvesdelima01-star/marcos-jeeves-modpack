"""Instalador do modpack Marcos Jeeves Edition (visual do Minecraft).

A lista do modpack (manifest.json) e os arquivos ficam no GitHub. O instalador
compara com o que já está instalado e baixa só o que é novo ou mudou.
"""
import base64, ctypes, datetime, hashlib, io, json, math, os, queue, random, shutil, subprocess
import sys, threading, time, traceback, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageTk, ImageDraw
import tkinter as tk
from tkinter import filedialog

try:
    import winsound
except ImportError:
    winsound = None

INSTALLER_VERSION = 4
GITHUB = 'murilogoncalvesdelima01-star/marcos-jeeves-modpack'
NAME = 'Marcos Jeeves Edition'
STATE_FILE = '.marcos-jeeves-instalado.json'

HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')

# Em teste, MJ_APPDATA troca a pasta AppData (não mexe nos launchers de verdade)
APPDATA = os.environ.get('MJ_APPDATA') or os.environ.get('APPDATA')
LOCAL = os.environ.get('MJ_APPDATA') or os.environ.get('LOCALAPPDATA') or APPDATA
CACHE = os.path.join(LOCAL, 'MarcosJeevesInstaller', 'cache')
UA = {'User-Agent': 'MarcosJeevesInstaller/%d' % INSTALLER_VERSION}

MAN = None          # manifest baixado do GitHub
VERSION_ID = None   # id da versão do Fabric (ex.: fabric-loader-0.19.5-26.2)


def fetch_manifest():
    """Lê o manifest.json do GitHub (MJ_MANIFEST aponta pra um arquivo local nos testes)."""
    global MAN, VERSION_ID
    local = os.environ.get('MJ_MANIFEST')
    if local:
        MAN = json.load(open(local, encoding='utf-8'))
    else:
        urls = ['https://api.github.com/repos/%s/contents/manifest.json?ref=main' % GITHUB,
                'https://raw.githubusercontent.com/%s/main/manifest.json?t=%d' % (GITHUB, time.time())]
        last = None
        for u in urls:
            try:
                h = dict(UA)
                if 'api.github.com' in u:
                    h['Accept'] = 'application/vnd.github.raw+json'
                MAN = json.load(urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=30))
                break
            except Exception as e:
                last = e
        else:
            raise IOError('Não consegui ler a lista do modpack no GitHub (%s). Confere a internet.' % last)
    VERSION_ID = 'fabric-loader-%s-%s' % (MAN['loader'], MAN['minecraft'])
    return MAN


# ======================================================================== lógica de instalação
def stamp():
    return datetime.datetime.now().strftime('%Y%m%d-%H%M%S')


_SHA_MEMO = {}


def sha1_of(path):
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key in _SHA_MEMO:
        return _SHA_MEMO[key]
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    _SHA_MEMO[key] = h.hexdigest()
    return _SHA_MEMO[key]


def find_prism():
    roots = [os.path.join(APPDATA, 'PrismLauncher')]
    if not os.environ.get('MJ_APPDATA'):
        roots.append(os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'PrismLauncher'))
    for r in roots:
        cfg = os.path.join(r, 'prismlauncher.cfg')
        if os.path.exists(cfg) or os.path.isdir(os.path.join(r, 'instances')):
            inst, icons = 'instances', 'icons'
            if os.path.exists(cfg):
                for line in open(cfg, encoding='utf-8', errors='ignore'):
                    k, _, v = line.strip().partition('=')
                    if k == 'InstanceDir' and v:
                        inst = v
                    elif k == 'IconsDir' and v:
                        icons = v
            inst = inst if os.path.isabs(inst) else os.path.join(r, inst)
            icons = icons if os.path.isabs(icons) else os.path.join(r, icons)
            return {'root': r, 'instances': inst, 'icons': icons}
    return None


def dot_minecraft():
    return os.path.join(APPDATA, '.minecraft')


def game_dirs(opts):
    """pastas do jogo de cada opção marcada (onde fica o arquivo de estado)."""
    out = {}
    p = find_prism()
    if opts.get('prism') and p:
        out['prism'] = os.path.join(p['instances'], NAME, 'minecraft')
    if opts.get('official'):
        out['official'] = os.path.join(dot_minecraft(), 'modpacks', NAME)
    if opts.get('others'):
        out['others'] = dot_minecraft()
    if opts.get('folder'):
        out['folder'] = opts['folder']
    return out


def unlock(path):
    """tira 'oculto' e 'somente leitura' (o Windows não deixa sobrescrever arquivo oculto)."""
    if not os.path.exists(path):
        return
    try:
        if os.name == 'nt':
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x80)
        os.chmod(path, 0o666)
    except Exception:
        pass


def read_state(gd):
    try:
        return json.load(open(os.path.join(gd, STATE_FILE), encoding='utf-8'))
    except Exception:
        return None


def desktop_dir():
    if os.environ.get('MJ_APPDATA'):
        return os.environ['MJ_APPDATA']
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
        if buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.expanduser('~')


def running(names):
    try:
        out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True,
                             creationflags=0x08000000).stdout.lower()
    except Exception:
        return []
    return [n for n in names if '"%s"' % n.lower() in out]


class Installer:
    def __init__(self, opts, report):
        self.o = opts
        self.report = report          # report(texto, fração 0..1)
        self.results = []
        if MAN is None:
            report('Lendo a lista do GitHub...', 0.0)
            fetch_manifest()
        self.all = MAN['files']
        self.tpl = {f['path'].split('/', 1)[1]: f for f in self.all if f['path'].startswith('_templates/')}
        self.files = [f for f in self.all if not f['path'].startswith('_templates/')
                      and (self.o.get('shaders') or f.get('optional') != 'shaders')]
        self.downloaded_bytes = 0
        self.downloaded_files = 0

    # ------------------------------------------------------------- o que precisa baixar
    def wanted_in(self, gd):
        """arquivos que faltam ou estão diferentes nessa pasta do jogo."""
        st = read_state(gd) or {}
        had = st.get('files', {})
        need = []
        for f in self.files:
            dst = os.path.join(gd, *f['path'].split('/'))
            if f['kind'] == 'config' and os.path.exists(dst) and had.get(f['path']) == f['sha1']:
                continue          # config que o pack não mudou: mantém o que a pessoa ajustou
            if os.path.exists(dst) and os.path.getsize(dst) == f['size'] and sha1_of(dst) == f['sha1']:
                continue
            need.append(f)
        return need

    def cached(self, f):
        return os.path.join(CACHE, f['sha1'])

    def download(self, files):
        need = {}
        for f in files:
            if f.get('empty'):
                continue
            c = self.cached(f)
            if os.path.exists(c) and os.path.getsize(c) == f['size'] and sha1_of(c) == f['sha1']:
                continue
            need[f['sha1']] = f
        need = list(need.values())
        total = sum(f['size'] for f in need) or 1
        done = [0]
        lock = threading.Lock()
        os.makedirs(CACHE, exist_ok=True)

        def get(f):
            dst = self.cached(f)
            last = None
            for tentativa in range(4):
                got = 0
                try:
                    tmp = dst + '.part'
                    req = urllib.request.Request(f['url'], headers=UA)
                    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as out:
                        while True:
                            b = r.read(1 << 16)
                            if not b:
                                break
                            out.write(b)
                            got += len(b)
                            with lock:
                                done[0] += len(b)
                    if sha1_of(tmp) != f['sha1']:
                        raise IOError('arquivo veio corrompido')
                    os.replace(tmp, dst)
                    return
                except Exception as e:
                    last = e
                    with lock:
                        done[0] -= got
                    time.sleep(1.5 * (tentativa + 1))
            raise IOError('Não consegui baixar %s (%s)' % (os.path.basename(f['path']), last))

        if not need:
            return 0
        with ThreadPoolExecutor(8) as ex:
            futs = [ex.submit(get, f) for f in need]
            while any(not x.done() for x in futs):
                time.sleep(0.1)
                self.report('Baixando... %.1f de %.1f MB (%d arquivo%s)' % (
                    done[0] / 1e6, total / 1e6, len(need), '' if len(need) == 1 else 's'), 0.8 * done[0] / total)
            for x in futs:
                x.result()
        self.downloaded_bytes += total
        self.downloaded_files += len(need)
        return len(need)

    def put(self, f, dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        unlock(dst)
        if f.get('empty'):
            open(dst, 'wb').close()
        else:
            shutil.copyfile(self.cached(f), dst)

    # ------------------------------------------------------------- copiar pro jogo
    def fill_game_dir(self, gd, label, backup_foreign_mods):
        os.makedirs(gd, exist_ok=True)
        st = read_state(gd)
        had = (st or {}).get('files', {})
        ours = {f['path'] for f in self.files}
        mods = os.path.join(gd, 'mods')
        # 1ª instalação: tira da frente os mods que não são do pack (vão pra backup, nada é apagado)
        if st is None and os.path.isdir(mods):
            alheios = [m for m in os.listdir(mods) if m.endswith('.jar') and 'mods/' + m not in ours]
            if alheios:
                bk = os.path.join(gd, ('mods-backup-' if backup_foreign_mods else 'mods-antigos-') + stamp())
                os.makedirs(bk, exist_ok=True)
                for m in alheios:
                    shutil.move(os.path.join(mods, m), os.path.join(bk, m))
        # atualização: o que saiu do pack e foi a gente que pôs (e ninguém mexeu) sai da pasta
        removed = 0
        for path, h in had.items():
            if path in ours or path.startswith('config/') or path.startswith('defaultconfigs/'):
                continue
            dst = os.path.join(gd, *path.split('/'))
            if os.path.exists(dst) and sha1_of(dst) == h:
                os.remove(dst)
                removed += 1
        need = self.wanted_in(gd)
        for i, f in enumerate(need):
            self.put(f, os.path.join(gd, *f['path'].split('/')))
            if i % 10 == 0:
                self.report('Copiando arquivos (%s)...' % label, None)
        opt = os.path.join(gd, 'options.txt')
        tpl_opt = self.cached(self.tpl['options.txt'])
        want = [l for l in open(tpl_opt, encoding='utf-8') if l.startswith('resourcePacks:')]
        if not os.path.exists(opt):
            shutil.copyfile(tpl_opt, opt)
        else:
            lines = open(opt, encoding='utf-8', errors='ignore').read().splitlines(True)
            lines = [l for l in lines if not l.startswith('resourcePacks:') and not l.startswith('incompatibleResourcePacks:')]
            if lines and not lines[-1].endswith('\n'):
                lines[-1] += '\n'
            unlock(opt)
            open(opt, 'w', encoding='utf-8').writelines(lines + want + ['incompatibleResourcePacks:[]\n'])
        sv = os.path.join(gd, 'servers.dat')
        if not os.path.exists(sv):
            shutil.copyfile(self.cached(self.tpl['servers.dat']), sv)
        if self.o.get('shaders') and MAN.get('shader'):
            ip = os.path.join(gd, 'config', 'iris.properties')
            os.makedirs(os.path.dirname(ip), exist_ok=True)
            props = {}
            if os.path.exists(ip):
                for l in open(ip, encoding='utf-8', errors='ignore'):
                    k, s_, v = l.strip().partition('=')
                    if s_ and not k.startswith('#'):
                        props[k] = v
            props['shaderPack'] = MAN['shader']
            props['enableShaders'] = 'true'
            unlock(ip)
            open(ip, 'w', encoding='utf-8').write(''.join('%s=%s\n' % kv for kv in props.items()))
        state = {'version': MAN['version'], 'shaders': bool(self.o.get('shaders')),
                 'files': {f['path']: f['sha1'] for f in self.files}}
        json.dump(state, open(os.path.join(gd, STATE_FILE), 'w', encoding='utf-8'), indent=1)
        return len(need), removed, (st or {}).get('version')

    def summary(self, label, res):
        n, removed, old = res
        if old is None:
            return '%s: instalado (versão %d)' % (label, MAN['version'])
        if n == 0 and removed == 0:
            return '%s: já estava em dia (versão %d)' % (label, MAN['version'])
        extra = ', %d removido%s' % (removed, '' if removed == 1 else 's') if removed else ''
        return '%s: atualizado da versão %s pra %d (%d arquivo%s novo%s%s)' % (
            label, old, MAN['version'], n, '' if n == 1 else 's', '' if n == 1 else 's', extra)

    def write_fabric_version(self, mc_root):
        vd = os.path.join(mc_root, 'versions', VERSION_ID)
        os.makedirs(vd, exist_ok=True)
        shutil.copyfile(self.cached(self.tpl['fabric-profile.json']), os.path.join(vd, VERSION_ID + '.json'))
        jar = os.path.join(vd, VERSION_ID + '.jar')
        if not os.path.exists(jar):
            open(jar, 'wb').close()

    # ------------------------------------------------------------- cada launcher
    def do_prism(self):
        p = find_prism()
        if not p:
            raise IOError('Prism Launcher não encontrado')
        inst = os.path.join(p['instances'], NAME)
        os.makedirs(inst, exist_ok=True)
        os.makedirs(p['icons'], exist_ok=True)
        shutil.copyfile(os.path.join(ASSETS, 'icon.png'), os.path.join(p['icons'], 'mjeeves.png'))
        cfg = os.path.join(inst, 'instance.cfg')
        if not os.path.exists(cfg):
            open(cfg, 'w', encoding='utf-8').write(
                '[General]\nConfigVersion=1.3\nInstanceType=OneSix\niconKey=mjeeves\nname=%s\n'
                'OverrideMemory=true\nMinMemAlloc=1024\nMaxMemAlloc=6144\n' % NAME)
        shutil.copyfile(self.cached(self.tpl['mmc-pack.json']), os.path.join(inst, 'mmc-pack.json'))
        res = self.fill_game_dir(os.path.join(inst, 'minecraft'), 'Prism', False)
        self.results.append(self.summary('Prism Launcher', res))

    def do_official(self):
        root = dot_minecraft()
        os.makedirs(root, exist_ok=True)
        self.write_fabric_version(root)
        gd = os.path.join(root, 'modpacks', NAME)
        res = self.fill_game_dir(gd, 'launcher oficial', False)
        icon = Image.open(os.path.join(ASSETS, 'icon.png')).resize((128, 128), Image.LANCZOS)
        bio = io.BytesIO()
        icon.save(bio, 'PNG')
        icon_uri = 'data:image/png;base64,' + base64.b64encode(bio.getvalue()).decode()
        now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
        files = [os.path.join(root, n) for n in ('launcher_profiles.json', 'launcher_profiles_microsoft_store.json')]
        existing = [f for f in files if os.path.exists(f)] or [files[0]]
        for pf in existing:
            data = {'profiles': {}, 'settings': {}, 'version': 3}
            if os.path.exists(pf):
                shutil.copyfile(pf, pf + '.antes-marcos-jeeves')
                try:
                    data = json.load(open(pf, encoding='utf-8'))
                except Exception:
                    pass
            prof = data.setdefault('profiles', {}).get('marcos-jeeves-edition', {})
            prof.update({'name': NAME, 'type': 'custom', 'lastVersionId': VERSION_ID, 'gameDir': gd,
                         'icon': icon_uri, 'lastUsed': now,
                         'javaArgs': '-Xmx6G -XX:+UnlockExperimentalVMOptions -XX:+UseG1GC'})
            prof.setdefault('created', now)
            data['profiles']['marcos-jeeves-edition'] = prof
            tmp = pf + '.tmp'
            json.dump(data, open(tmp, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
            os.replace(tmp, pf)
        self.results.append(self.summary('Launcher oficial', res))

    def do_others(self):
        root = dot_minecraft()
        self.write_fabric_version(root)
        res = self.fill_game_dir(root, '.minecraft', True)
        self.results.append(self.summary('Outros launchers (.minecraft)', res))

    def do_folder(self, path):
        res = self.fill_game_dir(path, 'pasta escolhida', True)
        self.results.append(self.summary('Outro launcher', res))

    def do_mrpack(self, path):
        idx = {'formatVersion': 1, 'game': 'minecraft', 'versionId': str(MAN['version']), 'name': NAME,
               'summary': 'Modpack do server Marcos Jeeves', 'files': [],
               'dependencies': {'minecraft': MAN['minecraft'], 'fabric-loader': MAN['loader']}}
        with zipfile.ZipFile(path + '.tmp', 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            for f in MAN['files']:
                if f['path'].startswith('_templates/'):
                    continue
                opt = f.get('optional') == 'shaders'
                if 'cdn.modrinth.com' in f.get('url', '') and f.get('sha512'):
                    idx['files'].append({'path': f['path'], 'hashes': {'sha1': f['sha1'], 'sha512': f['sha512']},
                                         'env': {'client': 'optional' if opt else 'required', 'server': 'unsupported'},
                                         'downloads': [f['url']], 'fileSize': f['size']})
                elif f.get('empty'):
                    z.writestr('overrides/' + f['path'], b'')
                else:
                    z.write(self.cached(f), 'overrides/' + f['path'])
            for n in ('options.txt', 'servers.dat'):
                z.write(self.cached(self.tpl[n]), 'overrides/' + n)
            z.writestr('modrinth.index.json', json.dumps(idx, indent=1, ensure_ascii=False))
        os.replace(path + '.tmp', path)
        self.results.append('Arquivo .mrpack salvo em %s' % path)

    def run(self):
        if MAN is None:
            self.report('Lendo a lista do GitHub...', 0.0)
            fetch_manifest()
        self.report('Vendo o que falta...', 0.0)
        need = list(self.tpl.values())
        for gd in game_dirs(self.o).values():
            need += self.wanted_in(gd)
        if self.o.get('mrpack'):
            need += [f for f in self.files if 'cdn.modrinth.com' not in f.get('url', '')]
        self.download(need)
        steps = [k for k in ('prism', 'official', 'others', 'folder', 'mrpack') if self.o.get(k)]
        for i, k in enumerate(steps):
            self.report('Instalando...', 0.8 + 0.2 * i / max(1, len(steps)))
            if k == 'folder':
                self.do_folder(self.o['folder'])
            elif k == 'mrpack':
                self.do_mrpack(self.o['mrpack'])
            else:
                getattr(self, 'do_' + k)()
        self.report('Pronto!', 1.0)
        return self.results


# ======================================================================== desenho estilo Minecraft
class Font:
    def __init__(self):
        d = json.load(open(os.path.join(ASSETS, 'font', 'glyphs.json'), encoding='utf-8'))
        self.g = d['glyphs']
        self.sheets = {}
        self.cache = {}

    def glyph(self, ch):
        info = self.g.get(ch) or self.g.get('?')
        if info is None:
            return None, 4
        fname, x, y, cw, chh, asc, adv, sc = info
        key = ch
        if key not in self.cache:
            if fname not in self.sheets:
                self.sheets[fname] = Image.open(os.path.join(ASSETS, 'font', fname)).convert('RGBA')
            im = self.sheets[fname].crop((x, y, x + cw, y + chh))
            if sc != 1:
                im = im.resize((max(1, round(cw * sc)), max(1, round(chh * sc))), Image.NEAREST)
            self.cache[key] = (im.getchannel('A'), asc)
        return self.cache[key], adv

    def width(self, s):
        return sum(4 if c == ' ' else self.glyph(c)[1] for c in s) - 1 if s else 0

    def draw(self, img, x, y, s, color=(255, 255, 255), shadow=True):
        """desenha em pixels do Minecraft (escala 1)."""
        sh = tuple(int(c * 0.25) for c in color)
        for pass_, (dx, col) in enumerate(((1, sh), (0, color)) if shadow else ((0, color),)):
            cx = x
            for c in s:
                if c == ' ':
                    cx += 4
                    continue
                (mask, asc), adv = self.glyph(c)
                if mask is not None:
                    solid = Image.new('RGBA', mask.size, col + (255,))
                    img.paste(solid, (cx + dx, y + 7 - asc + dx), mask)
                cx += adv


def nine_slice(src, w, h, b=3):
    sw, sh = src.size
    out = Image.new('RGBA', (w, h))
    xs = [(0, b, 0, b), (b, sw - b, b, w - b), (sw - b, sw, w - b, w)]
    ys = [(0, b, 0, b), (b, sh - b, b, h - b), (sh - b, sh, h - b, h)]
    for sx0, sx1, dx0, dx1 in xs:
        for sy0, sy1, dy0, dy1 in ys:
            if dx1 > dx0 and dy1 > dy0:
                out.paste(src.crop((sx0, sy0, sx1, sy1)).resize((dx1 - dx0, dy1 - dy0), Image.NEAREST), (dx0, dy0))
    return out


class Panorama:
    """Panorama do menu: as 6 fotos viram uma imagem 360 (feita uma vez) e
    cada quadro só "gira" essa imagem, em resolução cheia e sem travar."""

    EW, EH = 4096, 2048

    def __init__(self, w, h, pitch_deg=10.0, fov_deg=85.0):
        pre = os.path.join(ASSETS, 'pano360.jpg')
        if os.path.exists(pre):
            eq = np.asarray(Image.open(pre).convert('RGB'))
        else:
            eq = self.build_equirect()
        self.flat = eq.reshape(-1, 3)
        # raios da câmera (fixos): só o giro muda, e girar = deslocar a longitude
        t = math.tan(math.radians(fov_deg) / 2)
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
        rx = (2 * (xs + 0.5) / w - 1) * t * (w / h)
        ry = -(2 * (ys + 0.5) / h - 1) * t
        rz = np.ones_like(rx)
        p = math.radians(pitch_deg)
        y = ry * math.cos(p) - rz * math.sin(p)
        z = ry * math.sin(p) + rz * math.cos(p)
        x = rx
        lon = np.arctan2(x, z)                       # 0 = frente
        lat = np.arctan2(y, np.hypot(x, z))
        self.lon = ((lon / (2 * math.pi) + 0.5) * self.EW).astype(np.int64) % self.EW
        latp = np.clip(((0.5 - lat / math.pi) * self.EH).astype(np.int64), 0, self.EH - 1)
        self.base = latp * self.EW
        self.w, self.h = w, h

    def build_equirect(self):
        faces = np.stack([np.asarray(Image.open(os.path.join(ASSETS, 'pano', 'panorama_%d.png' % i)).convert('RGB'))
                          for i in range(6)]).astype(np.float32)
        n = faces.shape[1]
        out = np.zeros((self.EH, self.EW, 3), np.uint8)
        for r0 in range(0, self.EH, 256):
            r1 = min(self.EH, r0 + 256)
            ys, xs = np.mgrid[r0:r1, 0:self.EW].astype(np.float64)
            lon = ((xs + 0.5) / self.EW - 0.5) * 2 * math.pi
            lat = (0.5 - (ys + 0.5) / self.EH) * math.pi
            x = np.cos(lat) * np.sin(lon)
            z = np.cos(lat) * np.cos(lon)
            y = np.sin(lat)
            ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
            face = np.zeros(x.shape, np.int64)
            u = np.zeros_like(x)
            v = np.zeros_like(x)
            m = (az >= ax) & (az >= ay) & (z > 0); face[m] = 0; u[m] = x[m] / az[m]; v[m] = -y[m] / az[m]
            m = (ax > az) & (ax >= ay) & (x > 0); face[m] = 1; u[m] = -z[m] / ax[m]; v[m] = -y[m] / ax[m]
            m = (az >= ax) & (az >= ay) & (z <= 0); face[m] = 2; u[m] = -x[m] / az[m]; v[m] = -y[m] / az[m]
            m = (ax > az) & (ax >= ay) & (x <= 0); face[m] = 3; u[m] = z[m] / ax[m]; v[m] = -y[m] / ax[m]
            m = (ay > ax) & (ay > az) & (y > 0); face[m] = 4; u[m] = x[m] / ay[m]; v[m] = z[m] / ay[m]
            m = (ay > ax) & (ay > az) & (y <= 0); face[m] = 5; u[m] = x[m] / ay[m]; v[m] = -z[m] / ay[m]
            fu = np.clip((u + 1) * 0.5 * n - 0.5, 0, n - 1.001)
            fv = np.clip((v + 1) * 0.5 * n - 0.5, 0, n - 1.001)
            iu, iv = fu.astype(np.int64), fv.astype(np.int64)
            du, dv = (fu - iu)[..., None], (fv - iv)[..., None]
            c = (faces[face, iv, iu] * (1 - du) * (1 - dv) + faces[face, iv, iu + 1] * du * (1 - dv)
                 + faces[face, iv + 1, iu] * (1 - du) * dv + faces[face, iv + 1, iu + 1] * du * dv)
            out[r0:r1] = np.clip(c + 0.5, 0, 255).astype(np.uint8)
        return out

    @staticmethod
    def save_equirect(path):
        Image.fromarray(Panorama.__new__(Panorama).build_equirect()).save(path, quality=95, subsampling=0)

    def render(self, step):
        """step = quantos pixels da imagem 360 já girou (inteiro, 1 por quadro = giro liso)."""
        idx = self.base + (self.lon + step) % self.EW
        return self.flat[idx]


class App:
    S = 2                      # escala do GUI (1 pixel do Minecraft = 2 pixels)
    W, H = 1120, 680

    def __init__(self):
        self.root = tk.Tk()
        self.root.title('Instalador - ' + NAME)
        self.root.resizable(False, False)
        try:
            self.root.iconbitmap(os.path.join(HERE, 'icon.ico'))
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H, highlightthickness=0, bg='black')
        self.canvas.pack()
        self.font = Font()
        g = lambda n: Image.open(os.path.join(ASSETS, 'gui', n + '.png')).convert('RGBA')
        self.btn = {k: g(k) for k in ('button', 'button_highlighted', 'button_disabled')}
        self.chk = {k: g(k) for k in ('checkbox', 'checkbox_highlighted', 'checkbox_selected', 'checkbox_selected_highlighted')}
        self.sep = {k: g(k) for k in ('header_separator', 'footer_separator')}
        logo = Image.open(os.path.join(ASSETS, 'logo.png')).convert('RGBA')
        lw = 600
        self.logo = logo.resize((lw, round(logo.height * lw / logo.width)), Image.LANCZOS)
        self.pano = Panorama(self.W, self.H)
        self.frame_no = 0
        self.click = os.path.join(ASSETS, 'click.wav')
        self.splash = random.choice(['EU QUERO DAR O CUUU', 'eu já vi 9 pintos em toda minha vida',
                                     'Eu estalei o meu pau.', 'EU QUERO GOZAR EU QUERO GOZAR', 'Paracosmo',
                                     'kuku', 'TheW', 'Homem Invisivel'])
        p = find_prism()
        self.opts = {'prism': bool(p), 'official': True, 'others': False, 'mrpack': False, 'folder': None,
                     'shaders': True}
        self.prism_found = p
        self.screen = 'main'
        self.status, self.frac, self.results, self.error = '', 0.0, [], None
        self.hover = None
        self.widgets = []
        self.ui = None
        self.dirty = True
        self.t0 = time.time()
        self.q = queue.Queue()
        self.canvas.bind('<Motion>', self.on_move)
        self.canvas.bind('<Button-1>', self.on_click)
        self.canvas.bind('<MouseWheel>', self.on_wheel)
        self.canvas.bind('<B1-Motion>', self.on_drag)
        self.scroll = 0
        self.icons = {}
        self.icon_slots = []
        self.icons_loading = False
        self.img_id = self.canvas.create_image(0, 0, anchor='nw')
        self.man_state, self.man_err = 'loading', ''
        self.load_manifest()
        self.tick()
        if os.environ.get('MJ_SHOT'):
            self.root.after(2500, lambda: (self.last_frame.save(os.environ['MJ_SHOT']), self.root.destroy()))

    def load_manifest(self):
        self.man_state = 'loading'

        def work():
            try:
                fetch_manifest()
                self.q.put(('__man__', None))
            except Exception as ex:
                self.q.put(('__manerr__', str(ex)))
        threading.Thread(target=work, daemon=True).start()

    def installed(self, key):
        """versão instalada pra cada opção (None = não instalado)."""
        gd = game_dirs({key: self.opts.get('folder') if key == 'folder' else True}).get(key)
        st = read_state(gd) if gd else None
        return st.get('version') if st else None

    def status_sub(self, key, default):
        if self.man_state != 'ok':
            return default
        v = self.installed(key)
        if v is None:
            return default
        if v < MAN['version']:
            return 'versão %d instalada - tem a %d nova pra atualizar!' % (v, MAN['version'])
        return 'versão %d instalada - em dia' % v

    # ------------------------------------------------------------- aba "Ver mods"
    ROW = 24          # altura de cada linha (pixels do Minecraft)
    LIST_Y0, LIST_Y1 = 56, 284

    def mod_rows(self):
        if MAN is None:
            return []
        fs = [f for f in MAN['files'] if f.get('kind') in ('mod', 'resourcepack', 'shader')
              and not f['path'].endswith('.txt') and not f.get('library')]
        rows = []
        for kind, label in (('mod', 'Mods'), ('resourcepack', 'Resource packs'), ('shader', 'Shader')):
            part = sorted([f for f in fs if f['kind'] == kind], key=lambda f: (f.get('title') or f['path']).lower())
            if part:
                rows.append(('head', '%s (%d)' % (label, len(part))))
                rows += [('item', f) for f in part]
        return rows

    def max_scroll(self):
        vis = (self.LIST_Y1 - self.LIST_Y0) // self.ROW
        return max(0, len(self.mod_rows()) - vis)

    def on_wheel(self, e):
        if self.screen != 'mods':
            return
        self.scroll = max(0, min(self.max_scroll(), self.scroll - int(e.delta / 120) * 3))
        self.dirty = True

    def on_drag(self, e):
        # arrastar a barra de rolagem
        if self.screen != 'mods' or not getattr(self, 'bar', None):
            return
        x0, y0, h = self.bar
        if abs(e.x / self.S - x0) > 12:
            return
        frac = (e.y / self.S - y0) / max(1, h)
        self.scroll = max(0, min(self.max_scroll(), round(frac * self.max_scroll())))
        self.dirty = True

    def icon_key(self, f):
        return f.get('icon') or '__padrao__'

    def icon_file(self, url):
        return os.path.join(os.path.dirname(CACHE), 'icones', hashlib.sha1(url.encode()).hexdigest() + '.png')

    def icon_img(self, key):
        if key in self.icons:
            return self.icons[key]
        sz = 18 * self.S
        im = None
        if key == '__padrao__':
            im = Image.open(os.path.join(ASSETS, 'icon.png')).convert('RGBA')
        else:
            p = self.icon_file(key)
            if os.path.exists(p):
                try:
                    im = Image.open(p).convert('RGBA')
                except Exception:
                    im = None
        if im is None:
            ph = Image.new('RGBA', (sz, sz), (60, 60, 60, 255))
            ImageDraw.Draw(ph).rectangle((0, 0, sz - 1, sz - 1), outline=(110, 110, 110, 255), width=2)
            return ph
        small = max(im.size) <= 32
        im = im.resize((sz, sz), Image.NEAREST if small else Image.LANCZOS)
        self.icons[key] = im
        return im

    def load_icons(self):
        if self.icons_loading:
            return
        self.icons_loading = True
        urls = sorted({f['icon'] for k, f in self.mod_rows() if k == 'item' and f.get('icon')})

        def get(u):
            p = self.icon_file(u)
            if os.path.exists(p):
                return
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                data = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read()
                im = Image.open(io.BytesIO(data)).convert('RGBA')
                if max(im.size) > 64:
                    im.thumbnail((64, 64), Image.LANCZOS)
                im.save(p)
                self.icons.pop(u, None)
                self.q.put(('__icon__', None))
            except Exception:
                pass

        def work():
            with ThreadPoolExecutor(8) as ex:
                list(ex.map(get, urls))
            self.icons_loading = False
        threading.Thread(target=work, daemon=True).start()

    def fit(self, s, maxw):
        s = ' '.join((s or '').split())
        if self.font.width(s) <= maxw:
            return s
        while s and self.font.width(s + '...') > maxw:
            s = s[:-1]
        return s.rstrip() + '...'

    def draw_mods(self, img):
        W, H = self.W // self.S, self.H // self.S
        self.panel(img, 30, 26, W - 31, 292)
        rows = self.mod_rows()
        n_cfg = sum(1 for f in MAN['files'] if f.get('kind') == 'config')
        n_lib = sum(1 for f in MAN['files'] if f.get('library'))
        self.text(img, W // 2, 33, 'O que vem no modpack (versão %d)' % MAN['version'], (255, 255, 160), center=True)
        self.text(img, W // 2, 43, '+ %d bibliotecas (dependências), %d configs e o server já salvo' % (n_lib, n_cfg),
                  (130, 130, 130), center=True)
        vis = (self.LIST_Y1 - self.LIST_Y0) // self.ROW
        self.scroll = max(0, min(self.max_scroll(), self.scroll))
        self.icon_slots = []
        x0, tx = 44, 66
        right = W - 52
        d = ImageDraw.Draw(img)
        for i, (k, v) in enumerate(rows[self.scroll:self.scroll + vis]):
            y = self.LIST_Y0 + i * self.ROW
            if k == 'head':
                self.text(img, x0, y + 9, v, (255, 255, 85))
                d.line((x0, y + 19, right, y + 19), fill=(255, 255, 85, 90))
                continue
            f = v
            self.icon_slots.append((x0, y + 2, self.icon_key(f)))
            src = 'GitHub' if 'github' in f.get('url', '') else 'Modrinth'
            mb = f['size'] / 1e6
            info = '%s - %s' % (src, ('%.1f MB' % mb) if mb >= 0.1 else ('%d KB' % max(1, f['size'] // 1000)))
            title = self.fit(f.get('title') or os.path.basename(f['path']), right - tx - self.font.width(info) - 8)
            self.text(img, tx, y + 3, title)
            self.text(img, right - self.font.width(info), y + 3, info, (110, 110, 110))
            desc = f.get('desc') or os.path.basename(f['path'])
            if f.get('optional') == 'shaders':
                desc = '(opcional) ' + desc
            self.text(img, tx, y + 13, self.fit(desc, right - tx), (160, 160, 160))
        bx, by0, by1 = W - 44, self.LIST_Y0, self.LIST_Y1
        d.rectangle((bx, by0, bx + 5, by1), fill=(0, 0, 0, 200))
        ms = self.max_scroll()
        if ms > 0:
            th = max(12, int((by1 - by0) * vis / len(rows)))
            ty = by0 + int((by1 - by0 - th) * self.scroll / ms)
            d.rectangle((bx, ty, bx + 5, ty + th), fill=(128, 128, 128, 255))
            d.rectangle((bx, ty, bx + 4, ty + th - 1), fill=(192, 192, 192, 255))
            d.rectangle((bx + 1, ty + 1, bx + 4, ty + th - 1), fill=(160, 160, 160, 255))
        self.bar = (bx + 2, by0, by1 - by0)
        self.text(img, 32, 295, 'Rola com a roda do mouse', (150, 150, 150))
        self.button(img, 'mods_back', W // 2 - 75, 302, 150, 'Voltar')

    # ------------------------------------------------------------- utilidades de desenho
    def text(self, img, x, y, s, color=(255, 255, 255), center=False):
        if center:
            x -= self.font.width(s) // 2
        self.font.draw(img, x, y, s, color)

    def button(self, img, key, x, y, w, label, enabled=True, h=20):
        hov = self.hover == key and enabled
        src = self.btn['button_highlighted' if hov else 'button' if enabled else 'button_disabled']
        img.alpha_composite(nine_slice(src, w, h), (x, y))
        col = (255, 255, 255) if enabled else (160, 160, 160)
        self.text(img, x + w // 2, y + (h - 8) // 2, label, col, center=True)
        if enabled:
            self.widgets.append((key, x, y, w, h))

    def checkbox(self, img, key, x, y, label, sub=None, enabled=True):
        on = self.opts.get(key)
        hov = self.hover == key
        name = 'checkbox' + ('_selected' if on else '') + ('_highlighted' if hov else '')
        img.alpha_composite(self.chk[name], (x, y))
        col = (255, 255, 255) if enabled else (130, 130, 130)
        self.text(img, x + 21, y + 4 if not sub else y, label, col)
        if sub:
            self.text(img, x + 21, y + 10, sub, (160, 160, 160))
        w = 21 + max(self.font.width(label), self.font.width(sub or '')) + 2
        if enabled:
            self.widgets.append((key, x, y, w, 17))

    def panel(self, img, x0, y0, x1, y1):
        d = ImageDraw.Draw(img)
        d.rectangle((x0, y0, x1, y1), fill=(0, 0, 0, 150))
        hs, fs = self.sep['header_separator'], self.sep['footer_separator']
        for xx in range(x0, x1 + 1, hs.width):
            img.alpha_composite(hs.crop((0, 0, min(hs.width, x1 + 1 - xx), hs.height)), (xx, y0))
            img.alpha_composite(fs.crop((0, 0, min(fs.width, x1 + 1 - xx), fs.height)), (xx, y1 - fs.height + 1))

    # ------------------------------------------------------------- telas
    def build_ui(self):
        S, W, H = self.S, self.W // self.S, self.H // self.S
        img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        self.widgets = []
        if self.screen == 'main':
            self.panel(img, 90, 90, W - 91, 292)
            self.text(img, W // 2, 99, 'Onde você quer instalar?', (255, 255, 160), center=True)
            pf = self.prism_found
            self.checkbox(img, 'prism', 110, 117, 'Prism Launcher',
                          self.status_sub('prism', 'cria a instância pronta') if pf else 'não encontrado neste PC',
                          enabled=bool(pf))
            self.checkbox(img, 'official', 110, 143, 'Launcher oficial do Minecraft',
                          self.status_sub('official', 'cria um perfil separado'))
            self.checkbox(img, 'others', 110, 169, 'TLauncher, SKLauncher, Legacy...',
                          self.status_sub('others', 'põe direto na .minecraft (guarda seus mods)'))
            self.checkbox(img, 'mrpack', 110, 195, 'Arquivo .mrpack', 'pra Modrinth, Dawn, ATLauncher...')
            fd = self.opts.get('folder')
            if fd:
                sub = fd if self.font.width(fd) <= 300 else '...' + fd[-40:]
                while self.font.width(sub) > 300:
                    sub = '...' + sub[4:]
                if self.man_state == 'ok' and self.installed('folder') is not None:
                    sub = self.status_sub('folder', sub)
            else:
                sub = 'pra launcher que não tá na lista (escolhe a pasta)'
            self.checkbox(img, 'folder', 110, 221, 'Outro launcher', sub)
            self.checkbox(img, 'shaders', 110, 259, 'Shaders (Complementary)', 'desliga se o PC for fraco')
            ok = any(self.opts.get(k) for k in ('prism', 'official', 'others', 'mrpack', 'folder'))
            if self.man_state == 'err':
                self.button(img, 'retry', W // 2 - 170, 302, 110, 'Tentar de novo')
                self.text(img, 2, H - 10, 'Sem conexão com o GitHub. Confere a internet.', (255, 85, 85))
            else:
                marc = [k for k in ('prism', 'official', 'others', 'folder') if self.opts.get(k)]
                upd = (self.man_state == 'ok' and bool(marc) and not self.opts.get('mrpack')
                       and all(self.installed(k) is not None for k in marc))
                self.button(img, 'install', W // 2 - 170, 302, 110, 'Atualizar' if upd else 'Instalar',
                            ok and self.man_state == 'ok')
                if self.man_state == 'loading':
                    self.text(img, 2, H - 10, 'Lendo a lista do modpack no GitHub...', (170, 170, 170))
                else:
                    self.text(img, 2, H - 10, '%s - versão %d do modpack (Minecraft %s)' % (
                        NAME, MAN['version'], MAN['minecraft']), (255, 255, 255))
                    if MAN.get('instalador_versao', 0) > INSTALLER_VERSION:
                        self.text(img, 2, H - 21, 'Tem um instalador novo no GitHub! Baixa lá.', (255, 255, 85))
            self.button(img, 'mods', W // 2 - 55, 302, 110, 'Ver mods', self.man_state == 'ok')
            self.button(img, 'quit', W // 2 + 60, 302, 110, 'Sair')
        elif self.screen == 'mods':
            self.draw_mods(img)
        elif self.screen == 'busy':
            self.text(img, W // 2, 150, 'Instalando o ' + NAME, (255, 255, 255), center=True)
            self.text(img, W // 2, 168, self.status, (170, 170, 170), center=True)
            bx, by, bw = W // 2 - 140, 190, 280
            d = ImageDraw.Draw(img)
            d.rectangle((bx - 2, by - 2, bx + bw + 1, by + 7), fill=(255, 255, 255, 255))
            d.rectangle((bx - 1, by - 1, bx + bw, by + 6), fill=(0, 0, 0, 255))
            fw = int(bw * max(0.0, min(1.0, self.frac)))
            if fw > 0:
                d.rectangle((bx, by, bx + fw - 1, by + 5), fill=(128, 255, 128, 255))
            self.text(img, W // 2, 206, '%d%%' % int(self.frac * 100), (255, 255, 255), center=True)
        elif self.screen == 'done':
            self.panel(img, 50, 30, W - 51, 290)
            if self.error:
                self.text(img, W // 2, 42, 'Deu ruim na instalação :(', (255, 85, 85), center=True)
                y = 62
                for line in self.wrap(self.error, W - 100):
                    self.text(img, 64, y, line, (255, 200, 200))
                    y += 13
                self.text(img, W // 2, 268, 'Confere a internet e tenta de novo.', (170, 170, 170), center=True)
                self.button(img, 'back', W // 2 - 154, 302, 150, 'Tentar de novo')
            else:
                self.text(img, W // 2, 42, 'Instalado! Bom jogo :)', (85, 255, 85), center=True)
                y = 66
                for r in self.results:
                    for line in self.wrap('- ' + r, W - 100):
                        self.text(img, 64, y, line)
                        y += 13
                y += 10
                for tip in self.tips():
                    for line in self.wrap(tip, W - 100):
                        self.text(img, 64, y, line, (170, 170, 170))
                        y += 13
                self.button(img, 'open', W // 2 - 154, 302, 150, 'Abrir a pasta')
            self.button(img, 'quit', W // 2 + 4, 302, 150, 'Fechar')
        elif self.screen == 'warn':
            self.panel(img, 100, 110, W - 101, 250)
            self.text(img, W // 2, 122, 'Fecha o launcher antes', (255, 255, 85), center=True)
            y = 148
            for line in self.wrap(self.status, W - 240):
                self.text(img, 120, y, line)
                y += 13
            self.button(img, 'install', W // 2 - 154, 262, 150, 'Já fechei')
            self.button(img, 'back', W // 2 + 4, 262, 150, 'Voltar')
        self.ui = img.resize((self.W, self.H), Image.NEAREST)
        if self.screen == 'mods':
            for (x, y, key) in self.icon_slots:
                ic = self.icon_img(key)
                self.ui.paste(ic, (x * self.S, y * self.S), ic)

    def wrap(self, s, maxw):
        out, cur = [], ''
        for word in s.split(' '):
            t = (cur + ' ' + word).strip()
            if self.font.width(t) > maxw and cur:
                out.append(cur)
                cur = word
            else:
                cur = t
        if cur:
            out.append(cur)
        return out

    def tips(self):
        t = []
        if self.opts.get('prism'):
            t.append('Prism: a instância aparece na lista (se não aparecer, reabre o Prism).')
        if self.opts.get('official'):
            t.append('Launcher oficial: escolhe o perfil "%s" do lado do botão Jogar.' % NAME)
        if self.opts.get('others'):
            t.append('Outros: escolhe a versão %s na lista de versões.' % VERSION_ID)
        if self.opts.get('folder'):
            t.append('Outro launcher: deixa ele no Fabric 0.19.5 pro Minecraft 26.2 e aponta pra pasta escolhida.')
        if self.opts.get('mrpack'):
            t.append('.mrpack: no launcher, use Importar/Adicionar modpack e escolhe o arquivo.')
        t.append('O server MarcosJeevesX.aternos.me já fica salvo no Multiplayer.')
        return t

    # ------------------------------------------------------------- eventos
    def hit(self, ex, ey):
        x, y = ex / self.S, ey / self.S
        for key, wx, wy, ww, wh in self.widgets:
            if wx <= x < wx + ww and wy <= y < wy + wh:
                return key
        return None

    def on_move(self, e):
        h = self.hit(e.x, e.y)
        if h != self.hover:
            self.hover = h
            self.canvas.config(cursor='hand2' if h else '')
            self.dirty = True

    def play_click(self):
        if winsound and os.path.exists(self.click):
            winsound.PlaySound(self.click, winsound.SND_FILENAME | winsound.SND_ASYNC)

    def on_click(self, e):
        k = self.hit(e.x, e.y)
        if not k:
            return
        self.play_click()
        if k == 'folder':
            if self.opts['folder']:
                self.opts['folder'] = None
            else:
                p = filedialog.askdirectory(title='Escolhe a pasta do jogo do launcher (onde fica ou vai ficar a pasta mods)')
                self.opts['folder'] = os.path.normpath(p) if p else None
        elif k in self.opts:
            self.opts[k] = not self.opts[k]
        elif k == 'quit':
            self.root.destroy()
            return
        elif k == 'mods':
            self.screen, self.scroll = 'mods', 0
            self.load_icons()
        elif k == 'mods_back':
            self.screen = 'main'
        elif k == 'retry':
            self.load_manifest()
        elif k == 'back':
            self.screen, self.error = 'main', None
        elif k == 'install':
            self.start({})
        elif k == 'open':
            for path in self.open_targets():
                if os.path.exists(path):
                    os.startfile(path)
                    break
        self.dirty = True

    def open_targets(self):
        out = []
        if self.opts.get('prism') and self.prism_found:
            out.append(os.path.join(self.prism_found['instances'], NAME))
        if self.opts.get('official'):
            out.append(os.path.join(dot_minecraft(), 'modpacks', NAME))
        if self.opts.get('folder'):
            out.append(self.opts['folder'])
        if self.opts.get('mrpack'):
            out.append(desktop_dir())
        out.append(dot_minecraft())
        return out

    def start(self, extra):
        o = {k: v for k, v in self.opts.items() if v}
        o.update(extra)
        if (o.get('official') or o.get('others')) and self.screen != 'warn':
            r = running(['MinecraftLauncher.exe', 'Minecraft.exe'])
            if r:
                self.status = ('O launcher do Minecraft está aberto (%s). Fecha ele, senão ele apaga o perfil '
                               'novo quando fechar.' % ', '.join(r))
                self.screen = 'warn'
                self.dirty = True
                return
        if o.get('mrpack'):
            o['mrpack'] = os.path.join(desktop_dir(), NAME + '.mrpack')
        self.screen, self.status, self.frac = 'busy', 'Preparando...', 0.0
        self.dirty = True

        def rep(s, f):
            self.q.put((s, f))

        def work():
            try:
                res = Installer(o, rep).run()
                self.q.put(('__done__', res))
            except Exception as ex:
                traceback.print_exc()
                self.q.put(('__err__', str(ex)))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------- laço de desenho
    def tick(self):
        try:
            while True:
                s, f = self.q.get_nowait()
                if s == '__icon__':
                    pass
                elif s == '__man__':
                    self.man_state = 'ok'
                elif s == '__manerr__':
                    self.man_state, self.man_err = 'err', f
                elif s == '__done__':
                    self.screen, self.results = 'done', f
                elif s == '__err__':
                    self.screen, self.error = 'done', f
                else:
                    self.status = s
                    if f is not None:
                        self.frac = f
                self.dirty = True
        except queue.Empty:
            pass
        t = time.time() - self.t0
        self.frame_no += 1
        arr = self.pano.render(self.frame_no)
        if self.screen != 'main':
            arr = (arr.astype(np.uint16) * 140 >> 8).astype(np.uint8)
        frame = Image.fromarray(arr)
        if self.screen == 'busy':
            if not hasattr(self, 'head'):
                self.head = Image.open(os.path.join(ASSETS, 'icon.png')).convert('RGBA').resize((128, 128), Image.LANCZOS)
            bob = int(math.sin(t * 3) * 6)
            frame.paste(self.head, ((self.W - 128) // 2, 150 + bob), self.head)
        if self.screen == 'main':
            lx = (self.W - self.logo.width) // 2
            frame.paste(self.logo, (lx, 34), self.logo)
            self.draw_splash(frame, lx + self.logo.width + 25, 102, t)
        if self.dirty or self.ui is None:
            self.build_ui()
            self.dirty = False
        frame.paste(self.ui, (0, 0), self.ui)
        self.last_frame = frame
        self.photo = ImageTk.PhotoImage(frame)
        self.canvas.itemconfig(self.img_id, image=self.photo)
        now = time.perf_counter()
        self.next_t = getattr(self, 'next_t', now) + 1 / 30
        if self.next_t < now - 0.2:
            self.next_t = now
        self.root.after(max(1, int((self.next_t - now) * 1000)), self.tick)

    def draw_splash(self, frame, cx, cy, t):
        if not hasattr(self, 'splash_img'):
            w = self.font.width(self.splash) + 2
            im = Image.new('RGBA', (w, 10), (0, 0, 0, 0))
            self.font.draw(im, 0, 0, self.splash, (255, 255, 0))
            big = im.resize((im.width * 8, im.height * 8), Image.NEAREST)
            self.splash_img = big.rotate(20, expand=True, resample=Image.BICUBIC)
            self.splash_w = w
        base = min(4.0, max(2.0, 1.8 * 100 / (self.splash_w + 32) * self.S))
        k = base * (1 - abs(math.sin((t % 1.0) * math.pi * 2)) * 0.055) / 8
        im = self.splash_img.resize((max(1, int(self.splash_img.width * k)), max(1, int(self.splash_img.height * k))),
                                    Image.LANCZOS)
        frame.paste(im, (int(cx - im.width / 2), int(cy - im.height / 2)), im)

    def run(self):
        self.root.mainloop()


if __name__ == '__main__':
    if '--headless' in sys.argv:
        o = json.loads(sys.argv[sys.argv.index('--headless') + 1])
        last = ['']

        def rep(s, f):
            if not s.startswith(('Copiando', 'Baixando')) or s[:8] != last[0][:8]:
                print(s, flush=True)
            last[0] = s
        ins = Installer(o, rep)
        res = ins.run()
        print('\n'.join(res))
        print('baixado: %.2f MB em %d arquivo(s)' % (ins.downloaded_bytes / 1e6, ins.downloaded_files))
    else:
        App().run()
