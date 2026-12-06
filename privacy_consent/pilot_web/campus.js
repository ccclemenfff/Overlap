const weekdayNames = ['周一','周二','周三','周四','周五','周六','周日'];

function control(form, name, title, type, value, required = false) {
  const label = document.createElement('label');
  label.textContent = title;
  let input;
  if (Array.isArray(type)) {
    input = document.createElement('select');
    for (const [key, text] of type) input.add(new Option(text, key));
  } else if (type === 'textarea') {
    input = document.createElement('textarea');
    input.rows = 2;
  } else {
    input = document.createElement('input');
    input.type = type;
  }
  input.name = name;
  input.required = required;
  if (type === 'checkbox') input.checked = value === true;
  else input.value = value ?? '';
  label.append(input);
  form.append(label);
  return input;
}

export function renderCampus(container, profile, saved, {node, work, save, withdraw}) {
  container.replaceChildren();
  for (const kind of ['gym','meal']) {
    const gym = kind === 'gym', old = saved[kind];
    const form = node('form');
    form.id = 'campus-' + kind;
    form.append(node('h3', gym ? '原本的训练安排' : '可选 · 练完后的晚饭'));
    if (old) form.append(node('p', '已保存 · ' + old.valid_from + ' 至 ' + old.valid_through));
    const sources = node('fieldset');
    sources.className = 'campus-sources';
    sources.append(node('legend','这项安排依据我的哪些话？'));
    const eligible = profile.items.filter(item => item.confirmed && item.match_allowed && item.report_id);
    for (const item of eligible) {
      const check = control(sources, 'evidence', item.text, 'checkbox', old?.evidence_ids?.includes(item.id));
      check.value = item.id;
    }
    if (!eligible.length) sources.append(node('p','先在上面的个人描述中展开相关句子，确认并允许用于匹配。'));
    form.append(sources);
    control(form,'campus','校区','text',old?.campus,true);
    control(form,'venue',gym ? '训练场馆' : '食堂','text',old?.venue,true);
    control(form,'weekday','每周哪一天',[['','请选择'],...weekdayNames.map((day,i) => [String(i),day])],old?.weekday,true);
    control(form,'start','通常开始时间','time',old?.start,true);
    control(form,'end','通常结束时间','time',old?.end,true);
    control(form,'valid_from','这段安排从哪天开始','date',old?.valid_from,true);
    control(form,'valid_through','最后适用日期','date',old?.valid_through,true);
    if (gym) {
      control(form,'welcome','如果在场馆自然碰见',
        [['','请选择'],['yes','我愿意打个招呼，各练各的'],['no','这段时间我想独练，不介绍']],
        old ? (old.welcome ? 'yes' : 'no') : '',true);
      control(form,'own_reason','我为什么愿意（可留空，只有自己看见）','textarea',old?.own_reason);
      control(form,'preview','我愿意让对方看到的匿名话（请省去姓名、场馆和时间）','textarea',old?.preview);
    }
    const match = control(form,'allow_match', '允许用以上依据、地点和时段核对这项生活交集','checkbox',old?.allow_match,true);
    const disclose = control(form,'allow_preview', gym ? '允许向收到提议的人展示上面的匿名话'
      : '若双方晚饭安排确有交集，允许向对方概括为「练完之后，原本的晚饭路线也有机会擦肩。」',
      'checkbox',old?.allow_preview);
    form.addEventListener('input', event => {
      if (event.target !== match && event.target !== disclose) {
        match.checked = false;
        disclose.checked = false;
      }
    });
    const submit = node('button',gym ? '保存训练安排' : '保存晚饭安排');
    submit.type = 'submit';
    form.append(submit);
    form.onsubmit = event => {
      event.preventDefault();
      void work(async () => {
        const values = new FormData(form);
        const evidence_ids = values.getAll('evidence');
        if (!evidence_ids.length) throw new Error('请选择能支持这项安排的本人描述。');
        const get = key => String(values.get(key) ?? '').trim();
        if (get('end') <= get('start') || get('valid_through') < get('valid_from'))
          throw new Error('请核对同一天的起止时间和适用日期。');
        if (gym && disclose.checked && !get('preview')) throw new Error('请先写下允许向对方展示的匿名话。');
        await save(kind, {profile_version:profile.version, evidence_ids, campus:get('campus'), venue:get('venue'),
          weekday:Number(get('weekday')), start:get('start'), end:get('end'),
          valid_from:get('valid_from'), valid_through:get('valid_through'), allow_match:match.checked, allow_preview:disclose.checked,
          ...(gym ? {welcome:get('welcome') === 'yes', own_reason:get('own_reason'), preview:get('preview')} : {})});
      });
    };
    if (old) {
      const remove = node('button', gym ? '撤回训练安排' : '撤回晚饭交集');
      remove.type = 'button'; remove.dataset.withdraw = '';
      remove.onclick = () => work(() => withdraw(kind));
      form.append(remove);
    }
    container.append(form);
  }
}
