import BpmnModdle from 'bpmn-moddle';
import fs from 'fs';
const moddle = new BpmnModdle();
for (const f of process.argv.slice(2)) {
  const xml = fs.readFileSync(f, 'utf8');
  try {
    const { rootElement, warnings } = await moddle.fromXML(xml);
    console.log(f.split('/').pop(), warnings.length ? 'FAIL' : 'ok', 'warnings:', warnings.length, warnings.slice(0,3).map(w => w.message));
  } catch (e) { console.log(f, 'FAIL', e.message); }
}
