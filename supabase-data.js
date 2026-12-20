// supabase-data.js — replaces data.js
// Fetches live data from Supabase, builds window.LT_DATA, then compiles & runs JSX.
// Any change saved in the admin panel is reflected on the next page load.

(async function () {
  const SUPABASE_URL = 'https://hsovwydscmwyyvsemudg.supabase.co';
  const SUPABASE_KEY = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imhzb3Z3eWRzY213eXl2c2VtdWRnIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODYxMDkzOTEsImV4cCI6MjEwMTY4NTM5MX0.OdiHpVogpp_5U7v-XxHdapRhpP-Zz--7Yw82X0zWruA';
  const MAP_URL = 'https://maps.app.goo.gl/JcnKq69fj1RMw1RL7';

  const FAQ_QUERIES_V = '20260921b';

  const PLAIN_SCRIPTS = ['/faq-data.js?v=20260921b'];

  const JSX_SCRIPTS = [
    '/tweaks-panel.jsx?v=20260626b',
    '/shared.jsx?v=20261205a',
    '/screens.jsx?v=20261201a',
    '/app.jsx?v=20261220a',
  ];

  function rest(table, qs) {
    return fetch(`${SUPABASE_URL}/rest/v1/${table}?${qs}`, {
      headers: { apikey: SUPABASE_KEY, Authorization: `Bearer ${SUPABASE_KEY}` }
    }).then(r => r.json());
  }

  // ─── Load Supabase data ─────────────────────────────────────────────────────
  try {
    const [places, translations, regions, landmarks, dishes, facts, itineraries, stops] = await Promise.all([
      rest('places',           'select=*&order=slug'),
      rest('place_translations','select=*'),
      rest('regions',          'select=*&order=sort_order'),
      rest('landmarks',        'select=*&order=name_en'),
      rest('dishes',           'select=*&order=sort_order'),
      rest('facts',            'select=*&order=sort_order'),
      rest('itineraries',      'select=*&order=sort_order'),
      rest('itinerary_stops',  'select=*&order=sort_order'),
    ]);

    // Translation lookup: place UUID → { en: {...}, he: {...} }
    const byPlace = {};
    for (const t of translations) {
      if (!byPlace[t.place_id]) byPlace[t.place_id] = {};
      byPlace[t.place_id][t.lang] = t;
    }

    // UUID → slug lookup (itinerary stops reference places by UUID)
    const uuidToSlug = {};
    for (const p of places) uuidToSlug[p.id] = p.slug;

    // Stops lookup: itinerary_id → stops[]
    const byItin = {};
    for (const s of stops) {
      if (!byItin[s.itinerary_id]) byItin[s.itinerary_id] = [];
      byItin[s.itinerary_id].push(s);
    }

    const PLACES = places.map(p => {
      const en = byPlace[p.id]?.en || {};
      const he = byPlace[p.id]?.he || {};
      return {
        id:      p.slug,
        region:  p.region_id,
        kind:    p.category_id,
        name:    en.name || p.slug,
        type:    en.type_label || '',
        typeHe:  he.type_label || '',
        rating:  parseFloat(p.rating) || null,
        reviews: p.review_count,
        price:   p.price_range,
        emoji:   p.emoji || '📍',
        niv:     en.niv_tip || en.description || '',
        nivHe:   he.niv_tip || he.description || '',
        status:  p.is_published ? 'approved' : 'hidden',
        source:  p.source,
        lat:     p.lat,
        lng:     p.lng,
        hours:   p.hours_en || '',
        hoursHe: p.hours_he || '',
        website: p.website || '',
      };
    });


    const REGIONS = regions.map(r => ({
      id:          r.id,
      he:          { name: r.name_he, tag: r.tag_he,  blurb: r.blurb_he },
      en:          { name: r.name_en, tag: r.tag_en,  blurb: r.blurb_en },
      accent:      r.accent_color || '#C28840',
      placeholder: '',
    }));

    const LANDMARKS = landmarks.map(l => ({
      id:     l.id,
      region: l.region_id,
      he:     { name: l.name_he },
      en:     { name: l.name_en },
      lat:    l.lat,
      lng:    l.lng,
    }));

    // Special visual props only stored in code (not in DB)
    const DISH_VISUAL = {
      saltibarsciai: { liquid: '#f48fb1', spoon: true },
    };

    const DISHES = dishes.map(d => ({
      id:    d.id,
      emoji: d.emoji,
      bg:    d.bg_css,
      he:    { name: d.name_he, desc: d.desc_he, tag: d.tag_he },
      en:    { name: d.name_en, desc: d.desc_en, tag: d.tag_en },
      ...(DISH_VISUAL[d.id] || {}),
    }));

    const FACTS = facts.map(f => ({ en: f.text_en, he: f.text_he }));

    const ITINERARIES = itineraries.map(it => ({
      id:       it.id,
      duration: it.duration,
      region:   it.region_id || null,
      he:       { title: it.title_he, tagline: it.tagline_he },
      en:       { title: it.title_en, tagline: it.tagline_en },
      stops:    (byItin[it.id] || []).map(s => ({
        time:       s.time || '',
        timeEn:     s.time || '',
        placeId:    s.place_id ? (uuidToSlug[s.place_id] || null) : null,
        landmarkId: s.landmark_id || null,
        he:         s.note_he || '',
        en:         s.note_en || '',
        descHe:     s.desc_he || '',
        descEn:     s.desc_en || '',
      })),
    }));

    // Hardcoded places (pending Supabase write access)
    PLACES.push({
      id:      'zvirblio-puota',
      region:  'klaipeda',
      kind:    'cafe',
      name:    'Žvirblio puota',
      type:    'Bakery',
      typeHe:  'מאפייה',
      rating:  4.9,
      reviews: 134,
      price:   null,
      emoji:   '🥐',
      niv:     'A beautiful sourdough bakery at Liepų g. 64 in Klaipėda — known for exceptional cinnamon cardamom buns, creative brioche with caramelized onion and chorizo, and crusty sourdough loaves. Friendly staff, lovely atmosphere, and the kind of quality that makes it worth a special trip.',
      nivHe:   'מאפייה סיאורדו מקסימה ברחוב ליפו 64 בקלייפדה — ידועה בלחמניות קינמון והל יוצאות דופן, בריוש יצירתי עם בצל מקורמל וצ\'וריסו ולחמי מחמצת פריכים. צוות ידידותי, אווירה נעימה, ואיכות שמצדיקה ביקור מיוחד.',
      status:  'approved',
      source:  'niv',
      lat:     55.72069093161048,
      lng:     21.154540880189668,
      hours:   'Closes 19:00',
      hoursHe: 'סגירה 19:00',
      website: 'https://zvirbliopuota.lt/',
    });
    PLACES.push({
      id:      'musangas',
      region:  'klaipeda',
      kind:    'cafe',
      name:    'Musangas',
      type:    'Coffee Roaster',
      typeHe:  'בית קלייה לקפה',
      rating:  4.9,
      reviews: 137,
      price:   null,
      emoji:   '☕',
      niv:     'Minimalist coffee roaster and café at Liepų g. 64 in Klaipėda — a beautiful space with style, expert baristas, and outstanding coffee. Right next door to Žvirblio puota bakery, making them the perfect Klaipėda combo.',
      nivHe:   'בית קלייה לקפה מינימליסטי ובית קפה ברחוב ליפו 64 בקלייפדה — חלל יפהפה עם סטייל, בריסטה מקצועית וקפה מצוין. ממוקם ממש לצד מאפיית Žvirblio puota — שילוב מושלם.',
      status:  'approved',
      source:  'niv',
      lat:     55.72069093161048,
      lng:     21.154540880189668,
      hours:   'Closes 19:00',
      hoursHe: 'סגירה 19:00',
      website: 'https://musangas.lt/',
    });
    PLACES.push({
      id:      'private-baltics',
      region:  'vilnius',
      kind:    'activity',
      name:    'Private Baltics',
      type:    'Private Tours & Transfers',
      typeHe:  'סיורים פרטיים והסעות',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '🗺️',
      niv:     'Boutique travel organizer offering private tours and transfers across the Baltics since 2005. Whether you need a private guide for Vilnius, a transfer to Trakai, or a full Baltic itinerary — Private Baltics delivers a personalized, high-quality experience.',
      nivHe:   'מארגן נסיעות בוטיק המציע סיורים פרטיים והסעות ברחבי מדינות הבלטי מאז 2005. בין אם אתם מחפשים מדריך פרטי לווילנה, הסעה לטראקאי, או מסלול מרובה ימים — Private Baltics מספקים חוויה אישית ואיכותית.',
      status:  'approved',
      source:  'niv',
      lat:     null,
      lng:     null,
      hours:   '',
      hoursHe: '',
      website: 'https://www.privatebaltics.com/',
    });
    PLACES.push({
      id:      'vytautas-mineral-spa',
      region:  'countryside',
      kind:    'stay',
      name:    'Vytautas Mineral SPA',
      type:    'Mineral Spa Hotel',
      typeHe:  'מלון ספא מינרלי',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '♨️',
      niv:     'The only mineral spa hotel in the Baltic states, set in Birštonas on the Nemunas river. Built around the \'Sophia\' spring — a source containing 70 different minerals. Nine room types, indoor pools and saunas, a full spa menu (body, face, hair treatments), fitness area, and two restaurants: MOON (à la carte) and SUN Gastrobar.',
      nivHe:   'בית הספא המינרלי היחיד במדינות הבלטי, ממוקם בביירשטונס על נהר נמונס. נבנה סביב מעיין \'סופיה\' — מקור המכיל 70 מינרלים שונים. תשעה סוגי חדרים, בריכות וסאונות מקוריות, תפריט ספא מלא (טיפולי גוף, פנים ושיער), חדר כושר ושני מסעדות: MOON (à la carte) ו-SUN Gastrobar.',
      status:  'approved',
      source:  'niv',
      lat:     54.6099724,
      lng:     24.0210853,
      hours:   '24/7 reception',
      hoursHe: 'קבלה 24/7',
      website: 'https://www.vytautasmineralspa.lt/en',
    });

    PLACES.push({
      id:      'aukstoji-liskiava',
      region:  'countryside',
      kind:    'stay',
      name:    'Aukštoji Liškiava',
      type:    'Forest Spa Residence',
      typeHe:  'רזידנס ספא ביער',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '🌲',
      niv:     'A forest residence in Aušrinė village, Varėna district, in the pine forests of Dzūkija. Rooms with panoramic or sky windows, a restaurant with seasonal cuisine built on local venison and wild forest herbs, the Debesylas forest spa, and Šepšė, a Lithuanian sauna by a waterfall where you can cool your feet in a stream. The restaurant and sauna are by advance booking only.',
      nivHe:   'מתחם אירוח בכפר Aušrinė שבמחוז ורנה, בלב יערות האורן של דזוקיה. יש בו חדרים עם חלונות פנורמיים או חלונות לשמיים, מסעדה עם מטבח עונתי שמבוסס על בשר צבי מקומי ועשבי יער, ספא יער בשם Debesylas, וסאונה ליטאית בשם Šepšė ליד מפל, שבה אפשר לטבול את הרגליים בנחל קר. למסעדה ולסאונה צריך להזמין מראש.',
      status:  'approved',
      source:  'niv',
      lat:     54.0962965,
      lng:     24.0484039,
      hours:   '',
      hoursHe: '',
      website: 'https://aukstojiliskiava.lt/',
    });
    PLACES.push({
      id:      'red-brick',
      region:  'countryside',
      kind:    'restaurant',
      name:    'Red Brick',
      type:    'Farm-to-Table Restaurant',
      typeHe:  'מסעדת חווה',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '🧱',
      niv:     'A farm-to-table restaurant on Farmers Circle, an organic farm of over 600 hectares in Radiškis. Dinner is a 6 to 7 course menu, partly cooked over open fire, served in a restored former manor house with a history going back to the 19th century, using produce from the farm itself, including its own Black Angus beef. Guests can stay overnight at Sleepy Horse, a converted horse stable with 15 double rooms.',
      nivHe:   'מסעדת "מהחווה לשולחן" בחוות Farmers Circle, חווה אורגנית של יותר מ-600 הקטאר בכפר Radiškis. ארוחת הערב היא תפריט של 6 עד 7 מנות, שחלקן מבושלות על אש פתוחה. היא מוגשת בבית אחוזה משוחזר שההיסטוריה שלו מגיעה עד המאה ה-19, ומבוססת על תוצרת החווה, כולל בקר Black Angus שגדל במקום. אפשר גם ללון במקום, ב-Sleepy Horse, אורווה לשעבר שהוסבה לבית הארחה עם 15 חדרים זוגיים.',
      status:  'approved',
      source:  'niv',
      lat:     55.3389135,
      lng:     24.913265,
      hours:   '',
      hoursHe: '',
      website: 'https://red-brick.lt/',
    });
    PLACES.push({
      id:      'sanctum-nature',
      region:  'countryside',
      kind:    'stay',
      name:    'Sanctum Nature',
      type:    'Forest Retreat',
      typeHe:  'ריטריט ביער',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '🌿',
      niv:     'A retreat and event space in the forest near Vilnius, in Bezdonys. Seven private Forest Lofts cabins for quiet rest, a sauna and massage area, and a hall for events and team workations. The building was designed according to neuroaesthetics principles and won the Design for Wellbeing category at the 2026 Architizer A+Awards.',
      nivHe:   'מרחב ריטריט ואירועים ביער ליד וילנה, בכפר Bezdonys. יש בו שבע בקתות פרטיות (Forest Lofts) למנוחה שקטה, מתחם סאונה ועיסויים, ואולם לאירועים ולימי עבודה של צוותים. המבנה תוכנן לפי עקרונות של נוירו-אסתטיקה, וזכה בקטגוריית Design for Wellbeing בפרס Architizer A+ לשנת 2026.',
      status:  'approved',
      source:  'niv',
      lat:     54.8113329,
      lng:     25.5006694,
      hours:   '',
      hoursHe: '',
      website: 'https://sanctumnature.com/en/',
    });
    PLACES.push({
      id:      'ilzenberg-manor',
      region:  'countryside',
      kind:    'culture',
      name:    'Ilzenberg Manor',
      type:    'Historic Manor & Organic Farm',
      typeHe:  'אחוזה היסטורית וחווה אורגנית',
      rating:  null,
      reviews: null,
      price:   null,
      emoji:   '🏰',
      niv:     'A manor founded in 1515 in Rokiškis district, north-eastern Lithuania, between Lake Ilgis and Lake Apvalasai. Today it runs as a natural farming estate: a 17.5-hectare English-style park with over 3 km of walking paths and an oak more than 500 years old, an organic farm with cows, sheep and alpacas, late Classicist palace interiors, and wine made from the manor\'s own vineyard.',
      nivHe:   'אחוזה שנוסדה ב-1515 במחוז רוקישקיס שבצפון-מזרח ליטא, בין האגמים Ilgis ו-Apvalasai. כיום היא פועלת כמשק של חקלאות טבעית. יש בה פארק בסגנון אנגלי של כ-17.5 הקטאר עם יותר מ-3 ק"מ של שבילי הליכה ועץ אלון בן יותר מ-500 שנה, חווה אורגנית עם פרות, כבשים ואלפקות, ארמון עם פנים בסגנון קלאסיציסטי מאוחר, ויין שמיוצר מהכרם של האחוזה.',
      status:  'approved',
      source:  'niv',
      lat:     56.1576717,
      lng:     25.5193037,
      hours:   'Daily 10:00-18:00',
      hoursHe: 'כל יום 10:00-18:00',
      website: 'https://ilzenbergas.lt/en/',
    });

    // Places Niv wants at the top of the lists, in this order. Stable sort:
    // every other place keeps its current order behind them.
    const PIN_FIRST = ['aukstoji-liskiava', 'red-brick', 'sanctum-nature', 'ilzenberg-manor', 'seduva-jewish-museum'];
    const pinRank = (p) => { const i = PIN_FIRST.indexOf(p.id); return i === -1 ? PIN_FIRST.length : i; };
    PLACES.sort((a, b) => pinRank(a) - pinRank(b));

    window.LT_DATA = { REGIONS, PLACES, LANDMARKS, DISHES, ITINERARIES, FACTS, MAP_URL };

  } catch (err) {
    console.error('[LT] Supabase fetch failed:', err);
    // Empty fallback so app.jsx doesn't crash
    window.LT_DATA = {
      REGIONS: [], PLACES: [], LANDMARKS: [],
      DISHES: [], ITINERARIES: [], FACTS: [], MAP_URL
    };
  }

  // ─── The questions the FAQ asks come from real Search Console queries ────
  try {
    const qr = await fetch('/faq-queries.json?v=' + FAQ_QUERIES_V);
    if (qr.ok) window.LT_FAQ_QUERIES = await qr.json();
  } catch (err) {
    console.warn('[LT] FAQ query data unavailable, falling back to generic questions');
  }

  // ─── Plain JS first: the JSX below expects window.LT_FAQ to exist ─────────
  try {
    for (const src of PLAIN_SCRIPTS) {
      const resp = await fetch(src);
      (0, eval)(await resp.text());
    }
  } catch (err) {
    console.error('[LT] Failed to run plain scripts:', err);
  }

  // ─── Compile & run JSX scripts in order ────────────────────────────────────
  try {
    for (const src of JSX_SCRIPTS) {
      const resp = await fetch(src);
      const code = await resp.text();
      const compiled = Babel.transform(code, { presets: ['react'], plugins: ['transform-block-scoping'], filename: src }).code;
      (0, eval)(compiled);
    }
  } catch (err) {
    console.error('[LT] Failed to compile/run app scripts:', err);
  }

  // ─── Remove loading overlay ─────────────────────────────────────────────────
  const overlay = document.getElementById('lt-loading');
  if (overlay) overlay.remove();

})();
