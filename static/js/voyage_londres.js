(()=>{const root=document.querySelector('.vl'),csrf=root.dataset.csrf;let data=[],filter='all',current=null;const $=s=>document.querySelector(s), api=async(url,opt={})=>{opt.headers={...(opt.headers||{}),'X-CSRF-Token':csrf};const r=await fetch(url,opt),j=await r.json().catch(()=>({error:'Réponse serveur invalide'}));if(!r.ok)throw Error(j.error||'Erreur réseau');return j},toast=(m,e=false)=>{const x=$('#toast');x.textContent=m;x.className=e?'show error':'show';setTimeout(()=>x.className='',2600)},slug=s=>s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/\s/g,'-');
const escapeName=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const normalizeConvention=value=>{const key=slug(String(value??'').trim()).replace(/[_–—]+/g,'-');const aliases={'a-faire':'À faire','a-fair':'À faire','faire':'À faire','editee':'Éditée','edite':'Éditée','edition':'Éditée','signee':'Signée','signe':'Signée','transmise-opco':'Transmise OPCO','transmis-opco':'Transmise OPCO','transmise-a-l-opco':'Transmise OPCO','envoyee-opco':'Transmise OPCO'};return aliases[key]||'À faire'};
const isYes=value=>value===true||value===1||['1','true','oui','yes'].includes(String(value??'').trim().toLowerCase());
const statusClass=(field,value)=>field==='convention'?({'À faire':'status-red','Éditée':'status-orange','Signée':'status-yellow','Transmise OPCO':'status-green'}[normalizeConvention(value)]):isYes(value)?'status-green':'status-red';
const applyStatusClass=select=>{select.classList.remove('status-red','status-orange','status-yellow','status-green');select.classList.add(statusClass(select.dataset.field,select.value))};
const defs=[['active','Participants actifs',r=>r.statut==='active'],['annulee','Inscriptions annulées',r=>r.statut==='annulee'],['conv_faire','Conventions à faire',r=>r.statut==='active'&&normalizeConvention(r.convention)==='À faire'],['conv_editee','Conventions éditées',r=>r.statut==='active'&&normalizeConvention(r.convention)==='Éditée'],['conv_signee','Conventions signées',r=>r.statut==='active'&&normalizeConvention(r.convention)==='Signée'],['conv_opco','Conventions transmises OPCO',r=>r.statut==='active'&&normalizeConvention(r.convention)==='Transmise OPCO'],['opco_1','Prise en charge OPCO : Oui',r=>r.statut==='active'&&isYes(r.opco)],['opco_0','Prise en charge OPCO : Non',r=>r.statut==='active'&&!isYes(r.opco)],['billet_1','Billets réservés',r=>r.statut==='active'&&isYes(r.billet)],['billet_0','Billets non réservés',r=>r.statut==='active'&&!isYes(r.billet)],['hebergement_1','Hébergements réservés',r=>r.statut==='active'&&isYes(r.hebergement)],['hebergement_0','Hébergements non réservés',r=>r.statut==='active'&&!isYes(r.hebergement)],['passeport_1','Passeports : Oui',r=>r.statut==='active'&&isYes(r.passeport)],['passeport_0','Passeports : Non',r=>r.statut==='active'&&!isYes(r.passeport)],['immigration_1','Formulaires immigration : Oui',r=>r.statut==='active'&&isYes(r.immigration)],['immigration_0','Formulaires immigration : Non',r=>r.statut==='active'&&!isYes(r.immigration)]];
function select(field,val,id,values){if(field==='convention')val=normalizeConvention(val);else val=isYes(val)?1:0;return `<select class="status-select ${statusClass(field,val)}" data-field="${field}" data-id="${id}">${values.map(([v,l])=>`<option value="${v}" ${String(v)===String(val)?'selected':''}>${l}</option>`).join('')}</select>`}const yn=[[1,'Oui'],[0,'Non']],conv=['À faire','Éditée','Signée','Transmise OPCO'].map(x=>[x,x]);
const summary = $('#participantSummary'), details = $('#participantDetails');
const extra = [
  ['signatures','Signatures en cours', r => r.statut==='active' && r.signing_active],
  ['opco_wait','Accords OPCO en attente', r => r.statut==='active' && normalizeConvention(r.convention)==='Transmise OPCO' && !isYes(r.opco)],
  ['departure','Départs à préparer', r => r.statut==='active' && r.travel_count<4],
  ['passport_alert','Passeports à vérifier', r => r.statut==='active' && r.passport_alert],
];
defs.push(...extra);
defs.push(['prepare','Conventions à préparer',r => r.statut==='active' && r.needs_convention]);
const keys = ['active','prepare','signatures','opco_wait','departure'];
let student = new URLSearchParams(location.search).get('student');
const sheetURL = row => '/admin/candidat/'+encodeURIComponent(row.candidat_id)+'#londres';
const searchText = value => slug(String(value || '')).replace(/[-’']/g,'');
for (const [key,label] of defs) if(key!=='annulee') $('#statusFilter').add(new Option(label,key));
const sections = [
  ['expected','Groupe 2027',''],
  ['missing','À inscrire',''],
  ['review','À vérifier','Vérifiez les dates du contrat, la promotion ou la modalité indiquée sur chaque ligne.'],
  ['unlinked','Sans entreprise identifiée','Ces étudiants seront détectés dès que leur entreprise sera rattachée ou qu’un contrat confirmé couvrira le séjour.'],
  ['outside','Hors critères','Inscriptions conservées pour vérification. Ces dossiers ne sont pas comptés dans le groupe 2027.'],
  ['cancelled','Annulés','Les annulations sont conservées. Utilisez « Gérer » pour réactiver un dossier.']
];
let section='expected', suggestions=[], visibleMissing=[], selectedIds=[], loading=0;
const inGroup=(row,key)=>key==='missing' ? row.scope==='expected' && !row.registration : row.scope===key;
const combine=()=>[...suggestions,...data];
const candidateURL=r=>'/admin/candidat/'+encodeURIComponent(r.candidat_id);
const fullName=r=>AcademyNames.fullName(r.nom,r.prenom);
const info=r=>'<small>'+escapeName(r.bts?'BTS '+r.bts:'Formation à préciser')+' · '+
  (r.mode==='presentiel'?'Présentiel':r.mode==='distanciel'?'Distanciel':'Modalité à préciser')+'</small>'+
  (r.employer?'<span class="vl-company">'+escapeName(r.employer)+'</span>':'');
function rosterHeader(all) {
  const members=all.filter(r=>r.scope==='expected');
  const absent=members.filter(r=>!r.registration).length;
  const total=members.length;
  const enrolled=total-absent;
  $('#rosterTotal').textContent=total+' étudiant'+(total>1?'s':'')+' avec entreprise';
  $('#rosterDetail').textContent=total
    ? enrolled+' inscrit'+(enrolled>1?'s':'')+' au voyage'+(absent?' · '+absent+' à inscrire':' · Liste à jour')+
      '   —   '+[...new Set(members.map(r=>r.bts))].sort().map(b=>b+' ('+members.filter(r=>r.bts===b).length+')').join(' · ')
    : 'Aucun étudiant ne réunit actuellement les trois critères.';
  $('#rosterGroups').innerHTML=sections.map(([key,label])=>{
    const n=all.filter(row=>inGroup(row,key)).length;
    return '<button type="button" class="vl-group'+(key==='missing' && n?' needs-add':'')+
      '" data-group="'+key+'" aria-pressed="'+(section===key&&!student)+'">'+label+' <b>'+n+'</b></button>';
  }).join('');
}
function suggestedRow(row) {
  const expected=row.scope==='expected';
  const link=candidateURL(row)+(expected?'#londres':row.mode==='presentiel'?'#contrat-apprentissage':'#informations');
  return '<article class="vl-proposal"><div class="vl-summary-name"><a href="'+link+'">'+
    escapeName(fullName(row))+'</a>'+info(row)+'</div><div class="vl-proposal-reason">'+
    (expected?'<b>À inscrire</b><small>'+escapeName(row.roster_reason)+'</small>':escapeName(row.roster_reason))+
    '</div><div class="vl-summary-actions"><a class="link-btn" href="'+link+'">Voir la fiche</a>'+
    (expected?'<button class="small-btn" type="button" data-single="'+escapeName(row.candidat_id)+'">Inscrire</button>':'')+
    '</div></article>';
}
function changeGroup(group) {
  section=group;
  $('#courseFilter').value='';
  $('#participantQuery').value='';
  chooseView(false);
  filterBy('all');
}
$('#rosterGroups').onclick=e=>{
  const button=e.target.closest('[data-group]');
  if(button) changeGroup(button.dataset.group);
};
$('#courseFilter').onchange=()=>{if(student) setScope(null);render()};
$('#refreshRoster').onclick=()=>load();
window.addEventListener('pageshow', event=>{if(event.persisted) load()});
const dialog=$('#addDialog');
function propose(rows) {
  if(!rows.length) return;
  selectedIds=rows.map(r=>r.candidat_id);
  $('#addInfo').textContent='Du 8 au 12 novembre 2027 · '+rows.length+' étudiant'+(rows.length>1?'s':'');
  $('#addList').innerHTML=rows.map(r=>'<li><b>'+escapeName(fullName(r))+'</b> · BTS '+escapeName(r.bts)+
    '<small>'+escapeName(r.employer)+'</small></li>').join('');
  $('#confirmAdd').textContent=rows.length===1?'Confirmer l’inscription':'Confirmer les '+rows.length+' inscriptions';
  dialog.showModal();
}
$('#addSelected').onclick=()=>propose(visibleMissing);
$('#pendingRows').onclick=e=>{
  const b=e.target.closest('[data-single]');
  if(b) propose(visibleMissing.filter(r=>r.candidat_id===b.dataset.single));
};
$('#closeAdd').onclick=()=>dialog.close();
$('#confirmAdd').onclick=async()=>{
  if(!selectedIds.length || $('#confirmAdd').disabled) return;
  $('#confirmAdd').disabled=true;
  $('#closeAdd').disabled=true;
  let added=false;
  try {
    const result=await api('/admin/voyage-londres/api/completer',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:selectedIds})});
    added=true;
    toast(result.added===0?'Dossiers déjà inscrits':result.added+' inscription'+(result.added>1?'s enregistrées':' enregistrée'));
  } catch(error) {
    toast(error.message,true);
  } finally {
    selectedIds=[];
    dialog.close();
    if(added){section='expected';filter='all';if(student)setScope(null)}
    await load();
    $('#confirmAdd').disabled=false;
    $('#closeAdd').disabled=false;
  }
};
dialog.oncancel=e=>{if($('#confirmAdd').disabled)e.preventDefault()};
function summaryRow(row) {
  const name = escapeName(AcademyNames.fullName(row.nom,row.prenom));
  const folder = '<a href="'+(row.has_london_sheet?sheetURL(row):candidateURL(row))+'">'+name+'</a>';
  const badge=row.scope==='expected'?'':'<span class="vl-exception">'+escapeName(row.roster_reason)+'</span>';
  const id = escapeName(row.id);
  const inactive = row.statut!=='active';
  const stage = row.signing_active ? 'Demande de signature' :
    row.signed_copy && normalizeConvention(row.convention)!=='Transmise OPCO' ? 'Signée' : normalizeConvention(row.convention);
  const count = Number(row.document_count || 0);
  return '<article class="vl-summary-row'+(inactive?' cancelled':'')+'">'+
    '<div class="vl-summary-name">'+folder+info(row)+badge+'</div>'+
    '<div><small>Suivi</small><strong>'+escapeName(row.london_action)+'</strong></div>'+
    '<div><small>Convention</small>'+escapeName(stage)+'</div>'+
    '<div><small>Accord OPCO</small>'+(isYes(row.opco)?'Reçu':'Non confirmé')+'</div>'+
    '<div><small>Départ</small>'+Number(row.travel_count)+' / 4'+(row.passport_alert?' · Vérifier le passeport':'')+'</div>'+
    '<div class="vl-summary-actions">'+
      (row.has_london_sheet ? '<a class="small-btn" href="'+sheetURL(row)+'">Ouvrir le dossier</a>' : '')+
      '<button class="link-btn docs" data-id="'+id+'">'+count+' fichier'+(count>1?'s':'')+'</button>'+
      '<button class="link-btn" data-more="'+id+'">Gérer</button>'+
    '</div></article>';
}
function chooseView(detailed) {
  details.hidden = !detailed;
  summary.hidden = detailed;
  $('#switchView').textContent = detailed ? 'Vue simplifiée' : 'Tableau détaillé';
  $('#switchView').setAttribute('aria-pressed',String(detailed));
}
function setScope(value) {
  student = value;
  const url = new URL(location.href);
  if (value) url.searchParams.set('student',value); else url.searchParams.delete('student');
  history.replaceState({},'',url);
}
function filterBy(value) {
  filter = value;
  if (student) setScope(null);
  render();
}
function reset() {
  changeGroup('expected');
}
$('#switchView').onclick = () => chooseView(details.hidden);
$('#showGroup').onclick = reset;
$('#statusFilter').onchange = e => filterBy(e.target.value);
$('#participantQuery').oninput = () => { if(student) setScope(null); render(); };
summary.addEventListener('click',e => {
  const more = e.target.closest('[data-more]');
  if (more) {
    const row = data.find(r=>r.id===more.dataset.more);
    if (!row) return;
    setScope(row.candidat_id);
    filter='all';$('#courseFilter').value='';$('#participantQuery').value='';chooseView(true);render();
    details.scrollIntoView({block:'nearest'});
  } else if (e.target.closest('.docs')) $('#rows').onclick(e);
});
function render() {
  const all=combine();
  const current=defs.find(d=>d[0]===filter);
  const [,label,note]=sections.find(s=>s[0]===section);
  rosterHeader(all);
  $('#groupName').textContent=student?'Dossier individuel':label;
  $('#groupNote').hidden=!note||!!student;
  $('#groupNote').textContent=note;
  $('#statusFilter').value=filter;
  $('#studentScope').hidden = !student;
  const showStats=section==='expected'&&!student;
  $('#progressGroup').hidden=!showStats;
  $('#statusBox').hidden=!showStats;
  const group=data.filter(r=>r.scope==='expected');
  $('#kpis').innerHTML = keys.map(key=>{
    const d = defs.find(item=>item[0]===key);
    return '<button class="kpi '+(filter===key?'active':'')+'" aria-pressed="'+(filter===key)+'" data-filter="'+key+'"><strong>'+group.filter(d[2]).length+'</strong><span>'+d[1]+'</span></button>';
  }).join('');
  const query = searchText($('#participantQuery').value);
  const bts=$('#courseFilter').value;
  const matches = all.filter(row => (student ? row.candidat_id===student : inGroup(row,section)) &&
    (!current || (row.registration && current[2](row))) && (!bts || row.bts===bts) &&
    (!query || [row.nom+' '+row.prenom,row.prenom+' '+row.nom,row.employer].some(value=>searchText(value).includes(query))));
  const sort = $('#sort').value;
  if (sort!=='default') matches.sort((a,b)=>sort==='date'?(b.created_at||'').localeCompare(a.created_at||''):(a[sort]||'').localeCompare(b[sort]||'','fr'));
  const rows=matches.filter(r=>r.registration);
  const pending=matches.filter(r=>!r.registration);
  visibleMissing=pending.filter(r=>r.scope==='expected');
  const n=visibleMissing.length;
  $('#addPanel').hidden=!n;
  $('#addTitle').textContent=n+(n>1?' étudiants à inscrire':' étudiant à inscrire');
  $('#addSelected').textContent=n>1?'Inscrire ces '+n+' étudiants':'Inscrire cet étudiant';
  $('#pendingRows').hidden=!pending.length;
  $('#pendingRows').innerHTML=pending.map(suggestedRow).join('');
  $('#resultCount').textContent = matches.length+' résultat'+(matches.length>1?'s':'');
  $('#switchView').hidden=rows.length===0;
  if(!rows.length)chooseView(false);
  summary.innerHTML = rows.map(summaryRow).join('') || (pending.length?'':'<p class="empty">Aucun participant ne correspond à cette recherche.</p>');
  $('#rows').innerHTML=rows.length?rows.map(r=>`<tr class="${r.statut==='annulee'?'cancelled':''}"><td>${escapeName(AcademyNames.firstName(r.prenom))}${r.has_london_sheet?'<br><a href="'+sheetURL(r)+'">Dossier Londres</a>':''}</td><td><b>${escapeName(AcademyNames.lastName(r.nom))}</b><br><span class="study-badge mode-${r.mode==='presentiel'?'presentiel':r.mode==='distanciel'?'distanciel':'unknown'}">${r.mode==='presentiel'?'En présentiel':r.mode==='distanciel'?'En distanciel':'Modalité à préciser'}</span><small class="vl-table-company">${escapeName(r.employer||'')}</small></td><td>${escapeName(r.email||'')}</td><td>${escapeName(r.tel||'')}</td><td>${select('convention',r.convention,r.id,conv)}</td><td>${select('opco',r.opco,r.id,yn)}</td><td>${select('billet',r.billet,r.id,yn)}</td><td>${select('hebergement',r.hebergement,r.id,yn)}</td><td><span class="status-badge ${statusClass('passeport',r.passeport)}">${isYes(r.passeport)?'Oui':'Non'}</span>${r.passeport_masque?'<br>'+escapeName(r.passeport_masque):''}<br><button class="small-btn passport" data-id="${r.id}">Modifier</button></td><td>${select('immigration',r.immigration,r.id,yn)}</td><td><button class="small-btn docs" data-id="${r.id}">Gérer les documents</button></td><td><div class="actions-cell">${r.statut==='active'?`<button class="small-btn danger status" data-id="${r.id}" data-status="annulee">Annuler l’inscription</button>`:`<button class="small-btn status" data-id="${r.id}" data-status="active">Réactiver</button>`}<button class="small-btn danger del" data-id="${r.id}">Supprimer l’inscription</button><a class="small-btn muted" target="_blank" href="/admin/voyage-londres/recapitulatif/${r.id}">Imprimer le récapitulatif</a></div></td></tr>`).join(''):'<tr><td colspan="12" class="empty">Aucune inscription ne correspond.</td></tr>'}
async function load(){
  const request=++loading;
  const refresh=$('#refreshRoster');
  refresh.disabled=true;
  refresh.textContent='Vérification…';
  try {
    const result=await api('/admin/voyage-londres/api/inscriptions');
    if(request!==loading) return;
    data=result.inscriptions;
    suggestions=result.suggestions;
    const bts=$('#courseFilter');
    const old=bts.value;
    bts.length=1;
    const courses=[...new Set(combine().map(r=>r.bts).filter(Boolean))].sort();
    for(const course of courses) bts.add(new Option('BTS '+course,course));
    if(courses.includes(old)) bts.value=old;
    $('#rosterError').hidden=true;
    render();
  } catch(e) {
    if(request!==loading)return;
    $('#rosterError').textContent='Impossible de vérifier les effectifs. Utilisez « Actualiser la liste » pour réessayer.';
    $('#rosterError').hidden=false;
    $('#rosterTotal').textContent='Effectifs à actualiser';
    $('#rosterDetail').textContent='Les informations affichées peuvent être incomplètes.';
    if(!data.length&&!suggestions.length)summary.textContent='';
  } finally {
    if(request===loading) {
      refresh.disabled=false;
      refresh.textContent='Actualiser la liste';
    }
  }
}
$('#kpis').onclick=e=>{const b=e.target.closest('[data-filter]');if(b)filterBy(filter===b.dataset.filter?'all':b.dataset.filter)};$('#resetFilter').onclick=reset;$('#sort').onchange=render;
let timer;$('#studentSearch').oninput=e=>{clearTimeout(timer);timer=setTimeout(async()=>{const box=$('#searchResults'),q=e.target.value.trim();if(!q){box.hidden=true;return}$('#searchLoading').textContent='…';try{const people=(await api('/admin/voyage-londres/api/recherche?q='+encodeURIComponent(q))).personnes;box.innerHTML=people.length?people.map(p=>`<div class="search-person"><div><b>${escapeName(AcademyNames.fullName(p.nom,p.prenom))}</b><span class="study-badge mode-${p.mode==='presentiel'?'presentiel':p.mode==='distanciel'?'distanciel':'unknown'}">${p.mode==='presentiel'?'En présentiel':p.mode==='distanciel'?'En distanciel':'Modalité à préciser'}</span><small>${escapeName(p.email||'E-mail non renseigné')}</small></div><button class="primary-btn enroll" data-cid="${escapeName(p.id)}" ${p.statut==='active'?'disabled':''}>${p.statut==='active'?'Déjà inscrit':p.statut==='annulee'?'Réactiver l’inscription':'Inscription voyage'}</button></div>`).join(''):'<div class="empty">Aucune personne trouvée.</div>';box.hidden=false}catch(x){toast(x.message,true)}finally{$('#searchLoading').textContent=''}},275)};
$('#searchResults').onclick=async e=>{const b=e.target.closest('.enroll');if(!b)return;b.disabled=true;try{await api('/admin/voyage-londres/api/inscriptions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({candidat_id:b.dataset.cid})});toast('Inscription enregistrée');reset();setScope(b.dataset.cid);await load();$('#studentSearch').dispatchEvent(new Event('input'))}catch(x){toast(x.message,true);b.disabled=false}};
$('#rows').onchange=async e=>{const s=e.target.closest('.status-select');if(!s)return;applyStatusClass(s);s.disabled=true;try{let v=s.value;if(s.dataset.field!=='convention')v=Number(v);await api('/admin/voyage-londres/api/inscriptions/'+s.dataset.id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({[s.dataset.field]:v})});toast('Modification enregistrée');await load()}catch(x){toast(x.message,true);await load()}};
$('#rows').onclick=async e=>{const b=e.target.closest('button');if(!b)return;const r=data.find(x=>x.id===b.dataset.id);if(b.classList.contains('status')){if(b.dataset.status==='annulee'&&!confirm('Annuler cette inscription en conservant ses données ?'))return;await change(b.dataset.id,{statut:b.dataset.status})}if(b.classList.contains('del')){if(confirm('Suppression définitive : inscription et documents seront supprimés. Continuer ?'))try{await api('/admin/voyage-londres/api/inscriptions/'+b.dataset.id,{method:'DELETE'});toast('Inscription supprimée');load()}catch(x){toast(x.message,true)}}if(b.classList.contains('passport')){current=r;try{const detail=(await api(`/admin/voyage-londres/api/inscriptions/${r.id}/passeport`)).passeport,f=$('#passportForm');['passeport','numero_passeport','passeport_delivrance','passeport_expiration'].forEach(k=>f.elements[k].value=detail[k]??'');passportWarn();$('#passportModal').hidden=false}catch(x){toast(x.message,true)}}if(b.classList.contains('docs')){current=r;$('#docsModal').hidden=false;loadDocs()}};
async function change(id,d){try{await api('/admin/voyage-londres/api/inscriptions/'+id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});toast('Statut mis à jour');load()}catch(x){toast(x.message,true)}}
document.querySelectorAll('[data-close]').forEach(x=>x.onclick=()=>x.closest('.vl-modal').hidden=true);function passportWarn(){const exp=$('#passportForm').elements.passeport_expiration.value,w=$('#passportWarning');if(!exp){w.textContent='';return}const days=(new Date(exp)-new Date())/864e5;w.textContent=days<0?'⚠️ Ce passeport est expiré.':days<180?'⚠️ Ce passeport expire prochainement.':''}$('#passportForm').elements.passeport_expiration.onchange=passportWarn;
$('#passportForm').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target),d=Object.fromEntries(f);d.passeport=Number(d.passeport);try{await api(`/admin/voyage-londres/api/inscriptions/${current.id}/passeport`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});$('#passportModal').hidden=true;toast('Passeport enregistré');load()}catch(x){toast(x.message,true)}};
async function loadDocs(){try{const ds=(await api(`/admin/voyage-londres/api/inscriptions/${current.id}/documents`)).documents;$('#docsList').innerHTML=ds.length?ds.map(d=>`<div class="doc-row"><div><b>${escapeName(d.nom_original)}</b><small>${escapeName(d.categorie)} · ${new Date(d.created_at).toLocaleDateString('fr-FR')}</small></div><div><a class="small-btn" target="_blank" rel="noopener" href="/admin/voyage-londres/documents/${d.id}/telecharger">Ouvrir ↗</a> <button class="small-btn danger doc-del" data-id="${d.id}">Supprimer</button></div></div>`).join(''):'<p class="empty">Aucun document.</p>'}catch(x){toast(x.message,true)}}$('#docsForm').onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;try{await api(`/admin/voyage-londres/api/inscriptions/${current.id}/documents`,{method:'POST',body:new FormData(e.target)});e.target.reset();toast('Documents ajoutés');loadDocs();load()}catch(x){toast(x.message,true)}finally{b.disabled=false}};$('#docsList').onclick=async e=>{const b=e.target.closest('.doc-del');if(!b||!confirm('Supprimer définitivement ce document ?'))return;try{await api('/admin/voyage-londres/documents/'+b.dataset.id,{method:'DELETE'});toast('Document supprimé');loadDocs();load()}catch(x){toast(x.message,true)}};load();})();
