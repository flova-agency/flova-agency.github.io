"""Scénario complet Flova (atelier ineed.shopping) joué comme un humain, sur le vrai site.
Le serveur IA est simulé (aucune création réelle, aucun coût, aucune écriture en base).
La connexion Google est suivie jusqu'à la page de Google, sans identifiants."""
import asyncio, json, sys
from playwright.async_api import async_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else 'https://ineed.shopping'
FN = 'functions/v1/ineed-atelier'
APPAREILS = {
    'iPhone SE': dict(viewport={'width': 375, 'height': 667}, is_mobile=True, has_touch=True, device_scale_factor=2),
    'iPhone 15': dict(viewport={'width': 393, 'height': 852}, is_mobile=True, has_touch=True, device_scale_factor=3),
    'Ordinateur': dict(viewport={'width': 1366, 'height': 768}),
}
SITE = '<!doctype html><html><head><title>Salon Test</title></head><body><h1>Salon Test</h1><p>Rendez-vous</p></body></html>'


def faux_serveur():
    st = {'etape': 'plan', 'journal': [], 'nv': 0, 'publie': True, 'tours': 0}

    def chantier(html=False):
        c = {'id': '11111111-2222-3333-4444-555555555555', 'etape': st['etape'], 'journal': st['journal'], 'nv': st['nv'],
             'cree_le': '2026-12-03T19:00:00Z', 'maj_le': '2026-12-03T19:01:30Z', 'plan': {'nom': 'Salon Test', 'accroche': 'Vos rendez-vous en un geste'},
             'note': 92, 'slug': 'salon-test', 'publie': st['publie']}
        if html: c['html'] = SITE
        return c

    def repondre(corps):
        a = corps.get('action')
        if a == 'droits': return {'droits': {'restantes': 1, 'offre': 'gratuit'}}
        if a == 'cadrer': return {'cadrage': {'titre': 'Salon', 'resume': 'une appli de rendez-vous', 'questions': [
            {'id': 'q1', 'q': 'Pour qui ?', 'choix': ['Coiffeur', 'Barbier'], 'multi': False},
            {'id': 'q2', 'q': 'Quelles pages ?', 'choix': ['Accueil', 'Tarifs', 'Contact'], 'multi': True}]}}
        if a == 'construire': return {'id': '11111111-2222-3333-4444-555555555555'}
        if a == 'etat':
            st['tours'] += 1
            if st['tours'] >= 2 and st['etape'] in ('plan', 'construction'): st['etape'] = 'livre'
            if st['etape'] == 'retouche' and st['tours'] >= 1:
                st['etape'] = 'livre'; st['journal'] = st['journal'] + [{'etape': 'livre', 'texte': 'Retouche faite : mode sombre'}]
            return {'chantier': chantier(corps.get('html'))}
        if a == 'retoucher':
            st['etape'] = 'retouche'; st['tours'] = 0; st['nv'] += 1
            st['journal'] = st['journal'] + [{'etape': 'retouche', 'texte': 'Retouche demandée : ' + corps.get('consigne', '')}]
            return {'ok': True}
        if a in ('retirer', 'remettre'):
            st['publie'] = a == 'remettre'; return {'ok': True, 'publie': st['publie']}
        if a == 'par_slug': return {'chantier': chantier(True), 'html': SITE}
        return {'ok': True}
    return repondre


async def mesure(p, ecran):
    return await p.evaluate("""(ecran)=>{
      const w=document.documentElement.scrollWidth, vw=innerWidth;
      const vis=[...document.querySelectorAll('button,a,input,textarea')].filter(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&e.closest('.vue')?.classList.contains('on')!==false});
      const petits=vis.filter(e=>{const r=e.getBoundingClientRect();return (e.tagName==='BUTTON')&&r.height<40}).map(e=>(e.id||e.textContent.trim().slice(0,25)));
      return {debord: w>vw+1, petits:[...new Set(petits)].slice(0,6)};
    }""", ecran)


async def jouer(pw, nom, cfg):
    b = await pw.chromium.launch()
    ctx = await b.new_context(**cfg, locale='fr-BE')
    p = await ctx.new_page()
    erreurs, res = [], []
    p.on('pageerror', lambda e: erreurs.append(str(e)[:120]))
    p.on('console', lambda m: m.type == 'error' and erreurs.append(m.text[:120]))
    rep = faux_serveur(); google = {}

    async def route(r):
        u = r.request.url
        if FN in u and r.request.method == 'POST':
            corps = json.loads(r.request.post_data or '{}')
            return await r.fulfill(status=200, content_type='application/json', body=json.dumps(rep(corps)))
        if '/auth/v1/authorize' in u:
            google['url'] = u
            return await r.fulfill(status=200, content_type='text/html', body='<p>google</p>')
        await r.continue_()
    await p.route('**/*', route)

    async def ecran(etiquette, ok, detail=''):
        m = await mesure(p, etiquette)
        res.append({'appareil': nom, 'ecran': etiquette, 'ok': bool(ok), 'debord': m['debord'], 'petits': m['petits'], 'detail': detail})

    async def visible(sel, t=8000):
        try: await p.locator(sel).first.wait_for(state='visible', timeout=t); return True
        except Exception: return False

    # 1. accueil de l'atelier
    await p.goto(BASE + '/atelier/', wait_until='networkidle')
    await ecran('1 Demande (accueil)', await visible('#ordre'))
    # 2. demande trop courte -> message
    await p.click('#lancer'); await p.wait_for_timeout(300)
    msg = await p.text_content('#err-ordre')
    await ecran('2 Demande trop courte', bool(msg and msg.strip()), msg or '')
    # 3. vraie demande -> questions
    await p.fill('#ordre', 'Une appli de rendez-vous pour mon salon de coiffure')
    await p.click('#lancer')
    await ecran('3 Questions', await visible('#v-questions.on #question'))
    await p.click('#choix button >> nth=0'); await p.wait_for_timeout(600)
    await p.click('#choix button >> nth=0'); await p.click('#valider')
    # 4. fabrication puis livraison
    fab = await visible('#v-fab.on', 4000)
    await ecran('4 Fabrication', fab)
    liv = await visible('#v-livre.on', 15000)
    await ecran('5 Site livré', liv)
    # 6. modification
    await p.fill('#consigne', 'Ajoute un mode sombre'); await p.click('#b-retouche')
    ret = False
    try:
        await p.wait_for_function("()=>document.getElementById('toast').textContent.includes('Retouche')", timeout=15000); ret = True
    except Exception: pass
    await ecran('6 Modification', ret, await p.text_content('#toast') or '')
    # 7. mettre en ligne
    await p.click('#b-enligne')
    adr = await p.text_content('#adr-lien')
    await ecran('7 Mettre en ligne', adr == 'salon-test.ineed.shopping', adr or '')
    # 8. annuler la mise en ligne (retirer) puis remettre
    await p.click('#b-retirer'); await p.wait_for_timeout(400)
    t1 = await p.text_content('#b-retirer')
    await p.click('#b-retirer'); await p.wait_for_timeout(400)
    t2 = await p.text_content('#b-retirer')
    await ecran('8 Retirer puis remettre', t1 == 'Remettre en ligne' and t2 == 'Retirer du web', f'{t1} / {t2}')
    # 9. connexion Google (jusqu'à Google)
    await p.click('#garder [data-google]') if await p.locator('#garder:not([hidden]) [data-google]').count() else await p.click('#b-compte')
    await p.wait_for_timeout(1500)
    if 'url' not in google and await p.locator('#v-connexion.on [data-google]').count():
        await p.click('#v-connexion.on [data-google]'); await p.wait_for_timeout(1500)
    g = google.get('url', '')
    await ecran('9 Connexion Google', 'provider=google' in g and 'redirect_to=' in g, g[:90])
    # 10. vue visiteur (beau lien /p/<nom>)
    p2 = await ctx.new_page(); await p2.route('**/*', route)
    rsp = await p2.goto(BASE + '/p/salon-test', wait_until='networkidle')
    await p2.wait_for_timeout(1500)
    txt = await p2.evaluate("()=>document.body.innerText + [...document.querySelectorAll('iframe')].map(f=>f.srcdoc||'').join(' ')")
    p, p_old = p2, p
    await ecran('10 Vue visiteur /p/', 'Salon Test' in txt, f'HTTP {rsp.status}')
    p = p_old
    await b.close()
    return res, erreurs


async def main():
    tout, errs = [], {}
    async with async_playwright() as pw:
        for nom, cfg in APPAREILS.items():
            r, e = await jouer(pw, nom, cfg); tout += r; errs[nom] = e
    for r in tout:
        etat = 'VERT' if r['ok'] and not r['debord'] else 'ROUGE'
        print(f"{etat:5} | {r['appareil']:10} | {r['ecran']:24} | débord={r['debord']} | petits={r['petits']} | {r['detail']}")
    print('ERREURS CONSOLE', json.dumps(errs, ensure_ascii=False))
    v = sum(1 for r in tout if r['ok'] and not r['debord'])
    print(f'FIN {v}/{len(tout)} verts')

asyncio.run(main())
