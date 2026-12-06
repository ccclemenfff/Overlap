import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

const categories = { import: '导入', fact_correction: '事实纠正', preference_adjustment: '偏好调整', matching_scope: '匹配范围限制', data_deletion: '数据删除', future_exploration: '未来探索', confirmation: '用户核对', permission: '匹配授权' }
const sources = { report: 'AI 总结报告', conversation: '会话记录', supplement: '个人补充', sentence_comment: '局部评论', overall_comment: '整体修改', item_review: '逐条核对' }
const kinds = { fact: '事实陈述', tendency: '倾向', inference: '推测' }
const times = { long_term: '长期', recent: '近期', past: '过去', unspecified: '时间未说明' }
const intents = { none: '个人理解', seek: '期待的连接', avoid: '希望少一些', exclude: '明确排除', explore: '未来探索', only: '限定匹配范围' }
const roleLabels = { interest:'兴趣', need:'需求', skill:'能力', help_offer:'愿意提供帮助', perspective:'观点', activity:'活动', explore:'探索', host:'愿意带人体验', known:'旧识', occasion:'重联契机', peer_goal:'共同目标' }
const sceneLabels = { collaboration:'合作', advice:'经验答疑', discussion:'讨论', activity:'共同活动', exploration:'新领域探索', reconnection:'重新联系', peer_exchange:'同伴交流' }

async function api(path, options = {}) {
  const response = await fetch('/api/personal-agent/' + path, options)
  if (response.status === 204) return null
  const result = await response.json()
  if (!response.ok) {
    const error = new Error(typeof result.detail === 'string' ? result.detail : '输入格式有误，请检查后重试。')
    error.status = response.status
    throw error
  }
  return result
}
const json = (body, method='POST') => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

function Meta({ item }) {
  return <div className="meta">{[kinds[item.kind], item.time_hint || times[item.horizon], intents[item.intent], item.confirmed ? '本人已确认' : '待本人确认'].join(' · ')}</div>
}

function Review({ item, save, busy }) {
  const [confirmed, setConfirmed] = useState(item.confirmed)
  const [allowed, setAllowed] = useState(item.match_allowed)
  const [mapping, setMapping] = useState(item.binding ? JSON.stringify(item.binding, null, 2) : '')
  const [error, setError] = useState('')
  const isFact = item.intent === 'none'
  const isInvite = ['seek','explore'].includes(item.intent)
  const example = isFact ? '{"role":"skill","key":"watercolor"}' : isInvite
    ? '{"scene":"discussion","topics":["watercolor"],"channel":"online","window":{"start":"2026-12-10","end":"2026-12-12"}}'
    : '{"excluded_topics":["watercolor"]}'
  return <details className="review"><summary>核对依据与匹配授权</summary>
    <Meta item={item}/><blockquote>{item.evidence}</blockquote><small>{sources[item.source]} {item.source_hint}</small>
    <label className="check"><input type="checkbox" checked={confirmed} onChange={e=>{setConfirmed(e.target.checked); if (!e.target.checked) setAllowed(false)}}/>我确认这条描述准确</label>
    <label className="check"><input type="checkbox" checked={allowed} disabled={!confirmed} onChange={e=>setAllowed(e.target.checked)}/>允许用于发现连接</label>
    <details><summary>关系引擎参数（可选）</summary>
      <p className="hint">{isFact ? '可注明线索类型和共享主题键。' : isInvite ? '仅填写已确认的场景、主题、渠道和有效期。' : '注明明确排除的主题或场景。'} 示例仅供查看。</p>
      <textarea aria-label="关系引擎参数" value={mapping} placeholder={example} onChange={e=>setMapping(e.target.value)} />
      <small>{isFact ? Object.entries(roleLabels).map(([k,v])=>v+' '+k).join(' · ') : isInvite ? Object.entries(sceneLabels).map(([k,v])=>v+' '+k).join(' · ') : ''}</small>
    </details>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy} onClick={()=>{try {const binding=mapping.trim() ? JSON.parse(mapping) : null; setError(''); save({confirmed, match_allowed:allowed, binding})} catch {setError('请输入有效的 JSON 对象。')}}}>保存核对结果</button>
  </details>
}

function ImportBox({ version, busy, run, onDraft, useModel }) {
  const [source, setSource] = useState('report')
  const [text, setText] = useState('')
  const [name, setName] = useState(null)
  const [read, setRead] = useState(false)
  useEffect(()=>setRead(false),[useModel])
  const file = useRef(null)
  async function upload(f) {
    if (!f) return
    await run(async()=>{
      if (!/\.(md|markdown|txt)$/i.test(f.name) || f.size > 256*1024) throw new Error('请选择 256 KiB 以内的 Markdown 或文本文件。')
      let content
      try {content=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer())}
      catch {throw new Error('无法读取文件，请另存为 UTF-8 编码。')}
      setText(content); setName(f.name); setRead(false)
    })
    file.current.value=''
  }
  async function previewInput() {
    const base = {text,version,use_model:useModel}
    if (source==='report') onDraft(await api('reports/preview',json({...base,read_allowed:read,filename:name})))
    else onDraft(await api('imports/preview',json({...base,source})))
  }
  return <section className="panel">
    <h2>导入上下文</h2>
    <label htmlFor="source">材料来源</label>
    <select id="source" value={source} onChange={e=>setSource(e.target.value)}>{['report','conversation','supplement'].map(k=><option key={k} value={k}>{sources[k]}</option>)}</select>
    <label htmlFor="material">Markdown 或纯文本</label>
    <textarea id="material" rows="6" placeholder="粘贴你想交给 Agent 理解的内容…" value={text} onChange={e=>setText(e.target.value)}/>
    {name && <small>{name}</small>}
    <label className="check"><input type="checkbox" checked={read} onChange={e=>setRead(e.target.checked)}/>允许 Agent 读取上述材料，生成私有预览</label>
    <div className="actions"><button className="primary" disabled={busy || !read || !text.trim()} onClick={()=>run(previewInput)}>预览线索</button>
      <button disabled={busy} onClick={()=>file.current.click()}>选择文件</button>
      <input type="file" ref={file} accept=".md,.markdown,.txt" hidden onChange={e=>upload(e.target.files[0])}/></div>
    <small>UTF-8 · .md / .txt · 最大 256 KiB</small>
  </section>
}

function DraftComment({draft, busy, run, useModel, onDraft}) {
  const [value,setValue]=useState(''), [target,setTarget]=useState(''), [question,setQuestion]=useState('')
  const revise=async()=>{
    const result=await api('reports/'+draft.draft_id+'/feedback',json({target_id:target||null,text:value,use_model:useModel}))
    if (result.question) { setQuestion(result.question); return }
    onDraft(result)
  }
  return <details className="review"><summary>保存前修改描述</summary>
    <select aria-label="选择草稿中的句子" value={target} onChange={e=>setTarget(e.target.value)}>
      <option value="">整体修改</option>{draft.sentences.map(s=><option key={s.item_id} value={s.item_id}>{s.text}</option>)}
    </select>
    <textarea aria-label="草稿修改意见" value={value} onChange={e=>setValue(e.target.value)} placeholder="写下需要修正的内容…"/>
    {question && <p className="notice">{question}</p>}
    <button disabled={busy || !value.trim()} onClick={()=>run(revise)}>更新草稿</button>
  </details>
}

function App() {
  const [profile,setProfile] = useState(null), [history,setHistory] = useState([])
  const [tab,setTab] = useState('profile'), [selected,setSelected] = useState(null)
  const [text,setText] = useState(''), [draft,setDraft] = useState(null), [checked,setChecked] = useState([])
  const [busy,setBusy] = useState(false), [error,setError] = useState(''), [notice,setNotice] = useState('')
  const [question,setQuestion] = useState(''), [allowAI,setAllowAI] = useState(true)
  const useModel = !!profile?.model_available && allowAI
  const [composerKey,setComposerKey] = useState(0)
  const comment = useRef(null), preview = useRef(null)
  async function refresh() {
    setProfile(await api('profile'))
    setHistory(await api('versions'))
  }
  async function run(work) {
    setBusy(true); setError(''); setNotice('')
    try { await work() } catch (err) {
      setError(err.message)
      if (err.status === 409) {setDraft(null); setSelected(null); await refresh()}
    } finally {setBusy(false)}
  }
  useEffect(()=>{run(refresh)},[])
  useEffect(()=>{if (draft) preview.current?.scrollIntoView({block:'nearest'})},[draft])
  const getDraft = (data) => {
    setQuestion(data.question || '')
    if (data.question) {setDraft(null); return}
    setDraft(data); setChecked(data.changes.map(c=>c.item_id))
  }
  const target = profile?.items.find(i=>i.id===selected)
  function select(id) {
    setSelected(id); setDraft(null)
    // Keep an unresolved comment when the clarification asks the user to select its subject.
    if (!question) setText('')
    setQuestion('')
    comment.current?.focus({preventScroll:true})
  }
  return <div className="shell">
    <header><a href="/" aria-label="Overlap 个人 Agent"><span className="mark" aria-hidden="true">◒</span> Overlap</a><span>个人 Agent</span></header>
    <main>
      <div className="title"><div><h1>关于我的理解<span>。</span></h1><p>阅读 Agent 对你的描述，点选一句话就能留下修正。</p></div>
        {profile && <span className="version">版本 {profile.version}</span>}</div>
      <nav aria-label="个人上下文"><button aria-pressed={tab==='profile'} onClick={()=>setTab('profile')}>个人理解</button><button aria-pressed={tab==='history'} onClick={()=>{setTab('history');run(refresh)}}>修改记录</button></nav>
      {error && <p role="alert" className="alert">{error}</p>}{notice && <p role="status" className="notice">{notice}</p>}
      {!profile ? <button disabled={busy} onClick={()=>run(refresh)}>{busy?'正在读取…':'重新读取'}</button> : tab==='history' ?
        <section className="panel history"><h2>修改记录</h2>{!history.length && <p>首次保存后，修改前后的内容会出现在这里。</p>}
          {history.map(h=><article key={h.version+h.item_id}><strong>版本 {h.version} · {categories[h.category]}</strong>
            <small>{new Date(h.timestamp).toLocaleString()} · {sources[h.source]} · {h.confirmed?'用户已确认':'未确认'}</small>
            {h.redacted ? <p>原文已随数据删除，仅保留操作记录。</p> : <><p>修改前　{h.before?.text || '无'}</p><p>修改后　{h.after?.text || '无'}</p>
            {h.before && <small>匹配授权　{h.before.match_allowed?'已授权':'未授权'} → {h.after?.match_allowed?'已授权':'未授权'}</small>}</>}</article>)}</section> :
        <div className="columns"><div>
          <section className="portrait"><h2>个人描述</h2>{profile.items.length===0 ?
            <div className="empty"><span aria-hidden="true">“</span><p>这里将写下 Agent 对你的第一段理解。</p><small>从一份 AI 总结报告、一段会话，或你最近在做的事开始。</small></div>
            : <div className="sentences">{profile.sentences.map(s=><button className={selected===s.item_id?'selected':''} aria-pressed={selected===s.item_id} key={s.item_id} onClick={()=>select(s.item_id)}>{s.text}</button>)}</div>}
          </section>
          {target && <section className="panel selectedItem"><h3>选中的描述</h3><p>{target.text}</p><Review key={target.id+profile.version} item={target} busy={busy} save={opts=>run(async()=>{
            await api('items/'+target.id+'/review',json({...opts,version:profile.version},'PUT'));setDraft(null);await refresh();setNotice('核对结果已保存。')
          })}/></section>}
          <section className="panel"><div className="sectionTitle"><h2>{target?'逐句评论':'整体修改'}</h2>{target && <button className="link" onClick={()=>select(null)}>改为整体修改</button>}</div>
            <textarea ref={comment} aria-label="修改意见" rows="3" value={text} onChange={e=>{setText(e.target.value);setDraft(null)}} placeholder={target?'这句话哪里需要调整？':'你希望如何调整这段理解，或今后想认识什么样的人？'}/>
            {question && <p className="notice" role="status">{question}</p>}
            <button disabled={busy || !text.trim()} onClick={()=>run(async()=>getDraft(await api('feedback/preview',json({version:profile.version,target_id:selected,text,use_model:useModel}))))}>预览修改</button>
          </section>
        </div><aside>
          {profile.model_available && <label className="check model"><input type="checkbox" checked={useModel} onChange={e=>{setAllowAI(e.target.checked);setDraft(null)}}/>使用 Overlap AI（提交时将相关内容发给平台的模型服务商处理）</label>}
          <ImportBox key={composerKey} version={profile.version} busy={busy} run={run} onDraft={getDraft} useModel={useModel}/>
        </aside></div>}
      {tab==='profile' && draft && <section ref={preview} className="panel preview"><div className="sectionTitle"><h2>核对本次变更</h2><button className="link" disabled={busy} onClick={()=>run(async()=>{
        if (draft.report) await api('reports/'+draft.draft_id,{method:'DELETE'})
        setDraft(null)
      })}>取消</button></div>
        {draft.report && <><small>{draft.report.source_label} · {draft.report.method==='model'?'模型解析':'本地解析'}</small>
          <details><summary>资料范围与使用边界</summary><p>{draft.report.scope || '资料范围未说明'}</p><p style={{whiteSpace:'pre-line'}}>{draft.report.boundaries || '使用边界未说明'}</p></details>
          <DraftComment key={draft.draft_id} draft={draft} busy={busy} run={run} useModel={useModel} onDraft={getDraft}/></>}
        {draft.changes.map(c=>{const before=profile.items.find(i=>i.id===c.item_id); return <label key={c.item_id} className="change">
          <input type="checkbox" checked={checked.includes(c.item_id)} onChange={e=>setChecked(e.target.checked?[...checked,c.item_id]:checked.filter(id=>id!==c.item_id))}/>
          <div><strong>{categories[c.category]}</strong>{before && <p>原内容　{before.text}</p>}{c.after ? <><p>{c.after.text}</p><Meta item={c.after}/><small>依据　{c.after.evidence}</small>{c.category==='matching_scope' && !c.after.match_allowed && <small>匹配授权将关闭</small>}</> : <p>删除这条资料及其历史原文。</p>}</div></label>})}
        <button className="primary" disabled={busy || !checked.length} onClick={()=>run(async()=>{
          await api('commit',json({draft_id:draft.draft_id,selected:checked}));setDraft(null);setText('');setSelected(null);setQuestion('');setComposerKey(k=>k+1);await refresh();setNotice('已保存到个人上下文。')
        })}>应用所选变更（{checked.length}）</button></section>}
    </main></div>
}
createRoot(document.getElementById('root')).render(<App/>)

