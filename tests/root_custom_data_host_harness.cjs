// Execute compiled plugin/main.js against a minimal FairyGUI host for v0.21.4 root customData & remark.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const code = fs.readFileSync(path.join(__dirname, '../plugin/main.js'), 'utf8').split('App.add_onUpdate(onUpdate);')[0];
const list = arr => ({ get Count() { return arr.length; }, get_Item(i) { return arr[i]; } });

class Xml {
    constructor(name = 'component', attrs = {}, children = []) {
        this.name = name;
        this.attrs = { ...attrs };
        this.children = children;
        this.elements = list(this.children);
        this.attributes = {
            GetEnumerator: () => {
                const entries = Object.entries(this.attrs);
                let index = -1;
                return {
                    MoveNext: () => ++index < entries.length,
                    get Current() { return { Key: entries[index][0], Value: entries[index][1] }; },
                    Dispose() {}
                };
            }
        };
    }
    GetAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
    GetNode(n) { return this.children.find(c => c.name === n) || null; }
    ToXMLString() { return JSON.stringify(serializeXml(this)); }
}
const serializeXml = x => ({ n: x.name, a: x.attrs, c: x.children.map(serializeXml) });
const deserializeXml = d => new Xml(d.n, d.a, (d.c || []).map(deserializeXml));

function makeHarness() {
    let diskXml = '';
    const receiptFiles = new Map();
    let dropCustomDataOnDisk = false;
    let dropRemarkOnDisk = false;
    let diskRevision = 1;

    const childObj = {
        id: 'n1_lbl',
        name: 'title',
        objectType: 'text',
        x: 10, y: 20, width: 120, height: 32,
        scaleX: 1, scaleY: 1, pivotX: 0, pivotY: 0, anchor: false,
        rotation: 0, alpha: 1, visible: true, touchable: true, grayed: false, enabled: true, locked: false,
        text: 'Hello', icon: '', font: '', fontSize: 24, autoSize: 'none', groupId: '',
        customData: 'child-init',
        GetProperty(k) { return this[k]; },
        SetProperty(k, v) { this[k] = v; },
        SetPivot(px, py, a) { this.pivotX = px; this.pivotY = py; this.anchor = a; },
        SetSize(w, h) { this.width = w; this.height = h; },
        SetXY(x, y) { this.x = x; this.y = y; },
        Write() {
            const attrs = { id: this.id, name: this.name, xy: `${this.x},${this.y}`, size: `${this.width},${this.height}`, text: this.text };
            if (this.customData && !dropCustomDataOnDisk) attrs.customData = this.customData;
            return new Xml('text', attrs, []);
        }
    };

    const root = {
        id: 'root',
        name: 'TestRoot',
        objectType: 'component',
        resourceURL: 'ui://pkg01root1',
        x: 0, y: 0, width: 600, height: 400, viewWidth: 600, viewHeight: 400,
        scaleX: 1, scaleY: 1, pivotX: 0, pivotY: 0, anchor: false,
        rotation: 0, alpha: 1, visible: true, touchable: true, opaque: true, grayed: false, enabled: true, locked: false,
        customData: '',
        remark: '',
        margin: { left: 0, right: 0, top: 0, bottom: 0 },
        minWidth: 0, maxWidth: 0, minHeight: 0, maxHeight: 0,
        hitTestSource: null,
        controllers: list([]),
        transitions: { items: list([]) },
        children: list([childObj]),
        get numChildren() { return 1; },
        GetChildAt(i) { return i === 0 ? childObj : null; },
        GetProperty(k) { return this[k]; },
        SetProperty(k, v) { this[k] = v; },
        SetPivot(px, py, a) { this.pivotX = px; this.pivotY = py; this.anchor = a; },
        SetSize(w, h) { this.width = w; this.height = h; },
        SetXY(x, y) { this.x = x; this.y = y; },
        UpdateOverflow() {},
        Write_editMode() {
            const attrs = { size: `${this.width},${this.height}` };
            // 真实 FairyGUI Editor 6.1.4 根节点仅将 remark 序列化到 <component remark="...">（运行时 baseUserData），不序列化 root.customData。
            if (this.remark && !dropRemarkOnDisk) attrs.remark = this.remark;
            return new Xml('component', attrs, [new Xml('displayList', {}, [childObj.Write()])]);
        }
    };

    const doc = {
        docURL: 'ui://pkg01root1',
        displayTitle: 'TestRoot',
        isModified: false,
        savedVersion: 1,
        content: root,
        packageItem: { id: 'root1', name: 'TestRoot', file: 'C:\\MockUI\\TestRoot.xml', owner: { id: 'pkg01', name: 'PkgA' } },
        history: { CanUndo: () => false, CanRedo: () => false, GetPendingList: () => list([]) },
        GetSelection: () => list([]),
        SetModified(v) { this.isModified = Boolean(v); },
        RefreshInspectors() {},
        Save() {
            diskXml = root.Write_editMode().ToXMLString();
            this.isModified = false;
            this.savedVersion = ++diskRevision;
        }
    };
    diskXml = root.Write_editMode().ToXMLString();

    const CS = {
        System: {
            IO: {
                File: {
                    Exists: p => String(p).endsWith('.xml') ? true : receiptFiles.has(String(p)),
                    ReadAllText: p => String(p).endsWith('.xml') ? diskXml : receiptFiles.get(String(p)),
                    WriteAllText: (p, c) => { if (String(p).endsWith('.xml')) diskXml = c; else receiptFiles.set(String(p), c); },
                    Move: (src, dst) => { receiptFiles.set(String(dst), receiptFiles.get(String(src))); receiptFiles.delete(String(src)); },
                    Delete: p => receiptFiles.delete(String(p))
                },
                Directory: { Exists: () => true, CreateDirectory() {} },
                Path: {
                    Combine: (...p) => path.join(...p),
                    GetFullPath: p => path.resolve(p),
                    GetDirectoryName: p => path.dirname(String(p)),
                    IsPathRooted: p => path.isAbsolute(p),
                    DirectorySeparatorChar: '\\'
                },
                FileInfo: class { constructor() { this.Length = 10; } },
                SearchOption: { TopDirectoryOnly: 0 }
            },
            Diagnostics: { Process: { GetCurrentProcess: () => ({ Id: 1 }) } },
            String: String,
            Array: Array
        },
        UnityEngine: {
            Application: { runInBackground: true },
            Vector2: class { constructor(x, y) { this.x = x; this.y = y; } }
        },
        FairyGUI: {
            Utils: { XML: class { constructor(s) { return deserializeXml(JSON.parse(s)); } } },
            Stage: {}
        },
        FairyEditor: {
            FPackageItemType: { COMPONENT: 'component', IMAGE: 'image' },
            FObjectType: { MOVIECLIP: 'movieclip' },
            App: {
                project: {
                    id: 'proj1', name: 'Mock', basePath: 'C:\\MockUI', type: 'Unity',
                    allPackages: list([]),
                    GetItemByURL: url => url === 'ui://pkg01root1' ? doc.packageItem : null
                },
                docView: { OpenDocument: () => doc },
                activeDoc: doc,
                add_onUpdate() {}
            }
        }
    };

    const ctx = vm.createContext({
        CS,
        exports: {},
        require: id => id === 'puerts' ? { $typeof: x => x } : require(id),
        console, Date, JSON, Math, Number, String, Boolean, Array, Object, Set, Map, RegExp, Error
    });
    vm.runInContext(code, ctx);
    vm.runInContext('instanceStatusFile = "C:\\\\MockUI\\\\.agent\\\\instances\\\\1\\\\status.json";', ctx);
    const call = (action, params = {}) => ctx.handleCommand({ id: 'req-meta', action, params });
    return {
        ctx, call, doc, root, childObj,
        setDropCustomData: v => { dropCustomDataOnDisk = v; },
        setDropRemark: v => { dropRemarkOnDisk = v; }
    };
}

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test('container_settings reads, writes, saves and clears root customData/remark mapped to XML remark', () => {
    const h = makeHarness();
    const initial = h.call('get_container_settings');
    assert.equal(initial.settings.customData, '');
    assert.equal(initial.settings.remark, '');

    const updated = h.call('set_container_settings', {
        settings: { customData: '{"popupStyle":"fade"}' },
        save: true
    });
    assert.equal(updated.changed, true);
    assert.equal(updated.saved, true);
    assert.equal(updated.persisted, true);
    assert.equal(updated.after.customData, '{"popupStyle":"fade"}');
    assert.equal(updated.after.remark, '{"popupStyle":"fade"}');
    assert.equal(h.root.remark, '{"popupStyle":"fade"}');

    const byRemark = h.call('set_container_settings', {
        settings: { remark: '弹窗根备注' },
        save: true
    });
    assert.equal(byRemark.persisted, true);
    assert.equal(byRemark.after.customData, '弹窗根备注');
    assert.equal(byRemark.after.remark, '弹窗根备注');

    // Conflicting customData and remark in same call must be rejected
    assert.throws(() => h.call('set_container_settings', {
        settings: { customData: 'A', remark: 'B' }
    }), /两者值必须一致/);

    const readBack = h.call('get_container_settings');
    assert.equal(readBack.settings.customData, '弹窗根备注');
    assert.equal(readBack.settings.remark, '弹窗根备注');

    const cleared = h.call('set_container_settings', {
        settings: { customData: '' },
        save: true
    });
    assert.equal(cleared.after.customData, '');
    assert.equal(cleared.after.remark, '');
    assert.equal(cleared.persisted, true);
});

test('get_objects and verify_document cover root remark/customData and child customData', () => {
    const h = makeHarness();
    h.call('set_container_settings', {
        settings: { customData: 'root-meta' },
        save: true
    });

    const queried = h.call('get_objects', {
        documentUrl: 'ui://pkg01root1',
        targets: [{ path: 'root' }, { id: 'n1_lbl' }],
        fields: ['customData', 'remark']
    });
    assert.equal(queried.objects[0].customData, 'root-meta');
    assert.equal(queried.objects[0].remark, 'root-meta');
    assert.equal(queried.objects[1].customData, 'child-init');
    assert.equal(queried.objects[1].remark, null);

    const verifiedRoot = h.call('verify_document', {
        target: { path: 'root' },
        expected: { customData: 'root-meta', remark: 'root-meta' }
    });
    assert.equal(verifiedRoot.ok, true);
    assert.equal(verifiedRoot.persisted, true);

    const verifiedChild = h.call('verify_document', {
        target: { id: 'n1_lbl' },
        expected: { customData: 'child-init' }
    });
    assert.equal(verifiedChild.ok, true);
    assert.equal(verifiedChild.persisted, true);

    assert.throws(() => h.call('verify_document', {
        target: { path: 'root' },
        expected: { customData: 'wrong-value' }
    }), e => e.code === 'editor_rejected');
});

test('set_properties and set_property allow root customData/remark and reject child remark', () => {
    const h = makeHarness();
    const rootSet = h.call('set_properties', {
        target: { path: 'root' },
        properties: { customData: '{"k":1}', remark: '{"k":1}' },
        save: true
    });
    assert.equal(rootSet.persisted, true);
    assert.equal(rootSet.after.customData, '{"k":1}');
    assert.equal(rootSet.after.remark, '{"k":1}');

    assert.throws(() => h.call('set_properties', {
        target: { path: 'root' },
        properties: { customData: 'A', remark: 'B' }
    }), /两者值必须一致/);

    const childSet = h.call('set_properties', {
        target: { id: 'n1_lbl' },
        properties: { customData: 'child-next' },
        save: true
    });
    assert.equal(childSet.persisted, true);
    assert.equal(childSet.after.customData, 'child-next');

    const single = h.call('set_property', {
        target: { path: 'root' },
        property: 'customData',
        value: '单属性根数据'
    });
    assert.equal(single.before, '{"k":1}');
    assert.equal(single.after, '单属性根数据');
    assert.equal(h.root.remark, '单属性根数据');

    // Child remark must be rejected
    assert.throws(() => h.call('set_properties', {
        target: { id: 'n1_lbl' },
        properties: { remark: 'not-allowed' }
    }), /只能对当前文档根组件设置/);
    assert.throws(() => h.call('set_property', {
        target: { id: 'n1_lbl' },
        property: 'remark',
        value: 'not-allowed'
    }), /只能对当前文档根组件设置/);

    // Non-string rejected
    assert.throws(() => h.call('set_container_settings', { settings: { customData: 123 } }), /必须为字符串/);
    assert.throws(() => h.call('set_container_settings', { settings: { remark: null } }), /必须为字符串/);
});

test('disk XML dropping root remark or child customData fails persistence verification', () => {
    const h1 = makeHarness();
    h1.setDropRemark(true);
    assert.throws(() => h1.call('set_container_settings', {
        settings: { customData: 'must-persist' },
        save: true
    }), e => e.code === 'persistence_failed');

    const h2 = makeHarness();
    h2.setDropCustomData(true);
    assert.throws(() => h2.call('set_properties', {
        target: { id: 'n1_lbl' },
        properties: { customData: 'must-persist-child' },
        save: true
    }), e => e.code === 'persistence_failed');
});

test('apply_batch updates root customData/remark and child customData together', () => {
    const h = makeHarness();
    const rev = h.call('get_objects', { documentUrl: 'ui://pkg01root1', targets: [] }).revision;
    const batch = h.call('apply_batch', {
        documentUrl: 'ui://pkg01root1',
        expectedRevision: rev,
        operationKey: 'batch-custom-data-1',
        save: true,
        operations: [
            { action: 'set_container_settings', params: { settings: { customData: 'batch-root' } } },
            { action: 'set_properties', params: { target: { id: 'n1_lbl' }, properties: { customData: 'batch-child' } } }
        ]
    });
    assert.equal(batch.status, 'succeeded');
    assert.equal(batch.saved, true);
    const read = h.call('get_objects', {
        documentUrl: 'ui://pkg01root1',
        targets: [{ path: 'root' }, { id: 'n1_lbl' }],
        fields: ['customData', 'remark']
    });
    assert.equal(read.objects[0].customData, 'batch-root');
    assert.equal(read.objects[0].remark, 'batch-root');
    assert.equal(read.objects[1].customData, 'batch-child');
});

for (const [name, fn] of tests) {
    fn();
    console.log('PASS ' + name);
}
console.log(`${tests.length} root customData & remark host cases passed`);
