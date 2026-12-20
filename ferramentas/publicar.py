"""Publica o modpack no GitHub a partir da instância do Prism.

O que faz:
  1. Lê a instância (mods, resource packs ligados, shader, configs).
  2. Pergunta ao Modrinth quais mods ele tem (esses o instalador baixa de lá).
  3. O resto sobe pros "Releases" do GitHub, com o nome = sha1 do arquivo
     (só sobe o que ainda não está lá).
  4. Escreve o manifest.json (a lista que o instalador lê) e manda pro GitHub.

Uso: clicar em "Publicar atualização.bat" na pasta do repositório.
"""
import hashlib, json, os, re, shutil, struct, subprocess, sys, tempfile, urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(REPO, 'ferramentas', 'config.json'), encoding='utf-8'))
INST = CFG['instancia']
GAME = os.path.join(INST, 'minecraft')
GH = CFG['github']
TAG = CFG['release_arquivos']
UA = {'User-Agent': 'marcos-jeeves-modpack-publisher'}


def sha1_of(p):
    h = hashlib.sha1()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def run(*cmd, check=True, capture=False):
    r = subprocess.run(cmd, cwd=REPO, capture_output=capture, text=True)
    if check and r.returncode != 0:
        raise SystemExit('Falhou: %s\n%s' % (' '.join(cmd), (r.stderr or '') if capture else ''))
    return r


# ------------------------------------------------------------------ o que vai no pack
def enabled_resourcepacks():
    for line in open(os.path.join(GAME, 'options.txt'), encoding='utf-8'):
        if line.startswith('resourcePacks:'):
            return [p[5:] for p in json.loads(line.split(':', 1)[1]) if p.startswith('file/')]
    return []


def shader_pack():
    p = os.path.join(GAME, 'config', 'iris.properties')
    if os.path.exists(p):
        for line in open(p, encoding='utf-8'):
            if line.startswith('shaderPack='):
                return line.strip().split('=', 1)[1]
    return None


SKIP = re.compile(r'(\.bak($|\.)|^crash_assistant/|\.antes-|\.log$|^shine_preset_state)', re.I)

items = []   # (path relativo, caminho local, tipo)
for f in sorted(os.listdir(os.path.join(GAME, 'mods'))):
    if f.endswith('.jar'):
        items.append(('mods/' + f, os.path.join(GAME, 'mods', f), 'mod'))
for f in enabled_resourcepacks():
    p = os.path.join(GAME, 'resourcepacks', f)
    if os.path.isfile(p):
        items.append(('resourcepacks/' + f, p, 'resourcepack'))
sp = shader_pack()
if sp and os.path.isfile(os.path.join(GAME, 'shaderpacks', sp)):
    items.append(('shaderpacks/' + sp, os.path.join(GAME, 'shaderpacks', sp), 'shader'))
    if os.path.isfile(os.path.join(GAME, 'shaderpacks', sp + '.txt')):
        items.append(('shaderpacks/' + sp + '.txt', os.path.join(GAME, 'shaderpacks', sp + '.txt'), 'shader'))
for sub in ('config', 'defaultconfigs'):
    base = os.path.join(GAME, sub)
    for root, dirs, fs in os.walk(base):
        for f in fs:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, base).replace(os.sep, '/')
            if SKIP.search(rel) or SKIP.search(f):
                continue
            items.append((sub + '/' + rel, full, 'config'))
# packs que o Fabric liga sozinho na 1a vez: sem isso o jogo recarrega ao abrir
fdp = os.path.join(GAME, 'data', 'fabric_default_resource_packs.json')
if os.path.isfile(fdp):
    items.append(('data/fabric_default_resource_packs.json', fdp, 'config'))

print('Arquivos na instância:', len(items))
hashes = {p: sha1_of(l) for p, l, k in items}

# ------------------------------------------------------------------ Modrinth
ask = [hashes[p] for p, l, k in items if k in ('mod', 'resourcepack', 'shader') and not p.endswith('.txt')]
req = urllib.request.Request('https://api.modrinth.com/v2/version_files',
                             data=json.dumps({'hashes': ask, 'algorithm': 'sha1'}).encode(),
                             headers=dict(UA, **{'Content-Type': 'application/json'}))
mr = json.load(urllib.request.urlopen(req, timeout=60))

# ------------------------------------------------------------------ templates
tdir = tempfile.mkdtemp(prefix='mj-templates-')
opts = []
for line in open(os.path.join(GAME, 'options.txt'), encoding='utf-8'):
    line = line.rstrip('\n')
    if line.startswith('lastServer:'):
        line = 'lastServer:'
    elif line.startswith('incompatibleResourcePacks:'):
        line = 'incompatibleResourcePacks:[]'
    opts.append(line)
open(os.path.join(tdir, 'options.txt'), 'w', encoding='utf-8').write('\n'.join(opts) + '\n')


def nbt_str(s):
    b = s.encode('utf-8')
    return struct.pack('>H', len(b)) + b


def tag(t, name, body):
    return bytes([t]) + nbt_str(name) + body


entry = tag(8, 'ip', nbt_str(CFG['server'])) + tag(8, 'name', nbt_str(CFG['nome'])) + b'\x00'
open(os.path.join(tdir, 'servers.dat'), 'wb').write(
    tag(10, '', tag(9, 'servers', bytes([10]) + struct.pack('>i', 1) + entry) + b'\x00'))
pack = json.load(open(os.path.join(INST, 'mmc-pack.json'), encoding='utf-8'))
comp = {c['uid']: c.get('version') for c in pack['components']}
mc_ver, loader = comp['net.minecraft'], comp['net.fabricmc.fabric-loader']
shutil.copy(os.path.join(INST, 'mmc-pack.json'), os.path.join(tdir, 'mmc-pack.json'))
prof = urllib.request.urlopen(urllib.request.Request(
    'https://meta.fabricmc.net/v2/versions/loader/%s/%s/profile/json' % (mc_ver, loader), headers=UA), timeout=60).read()
json.loads(prof)
open(os.path.join(tdir, 'fabric-profile.json'), 'wb').write(prof)
for n in ('options.txt', 'servers.dat', 'mmc-pack.json', 'fabric-profile.json'):
    full = os.path.join(tdir, n)
    items.append(('_templates/' + n, full, 'template'))
    hashes['_templates/' + n] = sha1_of(full)

# ------------------------------------------------------------------ Releases do GitHub
r = run('gh', 'release', 'view', TAG, '--repo', GH, '--json', 'assets', check=False, capture=True)
if r.returncode != 0:
    run('gh', 'release', 'create', TAG, '--repo', GH, '--title', 'Arquivos do modpack',
        '--notes', 'Arquivos que o instalador baixa (nome = sha1). Não mexer na mão.')
    online = set()
else:
    online = {a['name'] for a in json.loads(r.stdout)['assets']}

base_url = 'https://github.com/%s/releases/download/%s/' % (GH, TAG)
files, upload = [], {}
for p, local, kind in items:
    h = hashes[p]
    e = {'path': p, 'sha1': h, 'size': os.path.getsize(local), 'kind': kind}
    if kind == 'shader':
        e['optional'] = 'shaders'
    v = mr.get(h)
    f = v and next((x for x in v['files'] if x['hashes'].get('sha1') == h), None)
    if e['size'] == 0:
        e['empty'] = True          # GitHub não aceita arquivo vazio; o instalador cria na hora
    elif f:
        e['url'] = f['url']
        e['sha512'] = f['hashes'].get('sha512')
    else:
        e['url'] = base_url + h
        if h not in online:
            upload[h] = local
    files.append(e)

if upload:
    stage = tempfile.mkdtemp(prefix='mj-upload-')
    names = []
    for h, local in upload.items():
        shutil.copyfile(local, os.path.join(stage, h))
        names.append(os.path.join(stage, h))
    print('Subindo %d arquivo(s) novo(s) pro GitHub...' % len(names))
    for i in range(0, len(names), 25):
        run('gh', 'release', 'upload', TAG, '--repo', GH, '--clobber', *names[i:i + 25])
    shutil.rmtree(stage, ignore_errors=True)

# ------------------------------------------------------------------ nome, descrição e ícone (pra aba de mods)
import io, zipfile
from PIL import Image

pids = sorted({v['project_id'] for v in mr.values()})
projects = {}
for i in range(0, len(pids), 80):
    u = 'https://api.modrinth.com/v2/projects?ids=' + urllib.request.quote(json.dumps(pids[i:i + 80]))
    for p in json.load(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60)):
        projects[p['id']] = p
icon_dir = os.path.join(REPO, 'icones')
os.makedirs(icon_dir, exist_ok=True)
raw_icons = 'https://raw.githubusercontent.com/%s/main/icones/' % GH
used_icons = set()


def clean(s):
    return re.sub('§.', '', s or '').strip()


def mcmeta_desc(d):
    if isinstance(d, str):
        return d
    if isinstance(d, dict):
        return (d.get('text') or '') + ''.join(mcmeta_desc(x) for x in d.get('extra', []))
    if isinstance(d, list):
        return ''.join(mcmeta_desc(x) for x in d)
    return ''


def save_icon(h, data):
    try:
        im = Image.open(io.BytesIO(data)).convert('RGBA')
        im.thumbnail((64, 64), Image.NEAREST if max(im.size) <= 64 else Image.LANCZOS)
        im.save(os.path.join(icon_dir, h + '.png'))
        used_icons.add(h + '.png')
        return raw_icons + h + '.png'
    except Exception:
        return None


local_of = {p: l for p, l, k in items}
LIBNAME = re.compile(r'(\bAPI\b|\bLib\b|Library|Framework|Config ?Lib|\bcore\b)', re.I)
for e in files:
    if e['kind'] not in ('mod', 'resourcepack', 'shader') or e['path'].endswith('.txt'):
        continue
    v = mr.get(e['sha1'])
    pj = projects.get(v['project_id']) if v else None
    if pj:
        e['title'], e['desc'], e['icon'] = pj['title'], pj.get('description', ''), pj.get('icon_url')
        e['page'] = 'https://modrinth.com/project/' + pj.get('slug', pj['id'])
        cats = set(pj.get('categories', [])) | set(pj.get('additional_categories', []))
        if 'library' in cats or LIBNAME.search(e['title']):
            e['library'] = True
        continue
    name = os.path.basename(e['path'])
    e['title'], e['desc'] = re.sub(r'\.(jar|zip)$', '', clean(name)), ''
    try:
        z = zipfile.ZipFile(local_of[e['path']])
        if e['kind'] == 'mod':
            fm = json.loads(z.read('fabric.mod.json').decode('utf-8', 'ignore'), strict=False)
            e['title'] = fm.get('name') or e['title']
            e['desc'] = fm.get('description', '')
            badges = (((fm.get('custom') or {}).get('modmenu') or {}).get('badges') or [])
            if 'library' in badges or LIBNAME.search(e['title']):
                e['library'] = True
            ic = fm.get('icon')
            if isinstance(ic, dict):
                ic = ic[max(ic, key=lambda k: int(k))]
            if ic:
                e['icon'] = save_icon(e['sha1'], z.read(ic.lstrip('/')))
        else:
            if 'pack.mcmeta' in z.namelist():
                e['desc'] = clean(mcmeta_desc(json.loads(z.read('pack.mcmeta').decode('utf-8', 'ignore'),
                                                         strict=False).get('pack', {}).get('description')))
            if 'pack.png' in z.namelist():
                e['icon'] = save_icon(e['sha1'], z.read('pack.png'))
    except Exception as ex:
        print('  (sem info de %s: %s)' % (name, ex))
    if not e.get('icon'):
        e.pop('icon', None)
for e in files:
    if e.get('title') in CFG.get('nao_e_biblioteca', []):
        e.pop('library', None)
for f in os.listdir(icon_dir):
    if f not in used_icons:
        os.remove(os.path.join(icon_dir, f))

# ------------------------------------------------------------------ manifest
mpath = os.path.join(REPO, 'manifest.json')
old = json.load(open(mpath, encoding='utf-8')) if os.path.exists(mpath) else {'version': 0, 'files': []}
old_set = {json.dumps(f, sort_keys=True) for f in old['files']}
new_set = {json.dumps(f, sort_keys=True) for f in files}
if (old_set == new_set and old.get('minecraft') == mc_ver and old.get('loader') == loader
        and old.get('instalador_versao') == CFG['instalador_versao']):
    print('Nada mudou desde a versão %s. Nada pra publicar.' % old['version'])
    sys.exit(0)

oldp = {f['path']: f['sha1'] for f in old['files']}
newp = {f['path']: f['sha1'] for f in files}
mods_add = sorted(p[5:] for p in newp if p.startswith('mods/') and p not in oldp)
mods_del = sorted(p[5:] for p in oldp if p.startswith('mods/') and p not in newp)
changed = sorted(p for p in newp if p in oldp and oldp[p] != newp[p])

man = {
    'name': CFG['nome'], 'version': old['version'] + 1, 'minecraft': mc_ver, 'loader': loader,
    'shader': sp, 'server': CFG['server'], 'instalador_versao': CFG['instalador_versao'],
    'files': files,
}
json.dump(man, open(mpath, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
print('\nVersão nova: %d' % man['version'])
for m in mods_add:
    print('  + ' + m)
for m in mods_del:
    print('  - ' + m)
print('  %d arquivo(s) alterado(s)' % len(changed))

msg = 'Modpack versão %d' % man['version']
run('git', 'add', '-A')
run('git', 'commit', '-q', '-m', msg)
run('git', 'push', '-q')
print('\nPublicado! Quem abrir o instalador agora recebe a versão %d.' % man['version'])
