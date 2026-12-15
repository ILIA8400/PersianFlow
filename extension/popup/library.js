function wireLibrary(env, t) {
  const {persianText, searchKey} = PersianFlow.settings;
  const $ = id => document.getElementById(id);
  const select = $('videos');
  let videos = [];
  const selected = () => videos[select.selectedIndex];
  const timestamp = ms => PersianFlow.vtt.msToVttTime(ms).replace('.', ',');
  function render() {
    const video = selected();
    const cues = video?.cues || [];
    $('copy').disabled = $('export').disabled = !cues.length;
    const query = searchKey($('search').value);
    const items = document.createDocumentFragment();
    for (const cue of cues) {
      if (query && !searchKey(cue.text).includes(query)) continue;
      const line = document.createElement('button');
      line.lang = 'fa';
      line.textContent = timestamp(cue.start_ms).slice(0,8) + '  ' + cue.text;
      line.onclick = async () => {
        const answer = await env.sendToTab({type:'pf-seek', id:video.id, ms:cue.start_ms});
        if (!answer?.ok && /^[\w-]{11}$/.test(video.id)) {
          chrome.tabs.create({url:`https://www.youtube.com/watch?v=${video.id}&t=${Math.floor(cue.start_ms/1000)}s`});
        }
      };
      items.append(line);
    }
    if (!items.childElementCount) items.append(t('متن زمان‌بندی‌شده‌ای پیدا نشد.', 'No timed subtitles found.'));
    $('lines').replaceChildren(items);
  }
  async function load() {
    const current = await env.sendToTab({type:'pf-transcript'});
    const {pfHistory = []} = env.preview ? {} : await chrome.storage.local.get('pfHistory');
    videos = current?.cues?.length ? [current, ...pfHistory.filter(v => v.id !== current.id)] : pfHistory;
    // Normalize older saved subtitles for display, copying and SRT export.
    for (const video of videos) {
      for (const cue of video.cues || []) cue.text = persianText(cue.text);
    }
    select.replaceChildren(...videos.map(v => new Option(v.title, v.id)));
    render();
  }
  $('library').ontoggle = () => { if ($('library').open) load(); };
  select.onchange = $('search').oninput = render;
  $('clear').onclick = async () => {
    if (!env.preview && confirm(t('تاریخچه پاک شود؟','Clear saved history?'))) {
      await chrome.storage.local.remove('pfHistory');
      await load();
    }
  };
  $('copy').onclick = async () => {
    await navigator.clipboard.writeText(selected().cues.map(c => c.text).join('\n'));
    $('copy').textContent = '✓';
    setTimeout(() => $('copy').textContent = t('کپی','Copy'), 1200);
  };
  $('export').onclick = () => {
    const srt = selected().cues.map((c,i) => `${i+1}\n${timestamp(c.start_ms)} --> ${timestamp(c.end_ms)}\n${c.text}\n`).join('\n');
    const link = document.createElement('a');
    link.download = selected().id + '.fa.srt';
    link.href = URL.createObjectURL(new Blob(['\ufeff', srt], {type:'text/plain;charset=utf-8'}));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  };
}
