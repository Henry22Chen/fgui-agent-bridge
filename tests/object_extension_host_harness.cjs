// Execute the compiled plugin against a minimal host for v0.21.1 capabilities:
// create_object(loader3d), get/set_loader(loader3d), controller page remarks, and convert_object.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const code = fs.readFileSync(path.join(__dirname, '../plugin/main.js'), 'utf8').split('App.add_onUpdate(onUpdate);')[0];
const list = a => ({ get Count() { return a.length; }, get_Item: i => a[i] });

class Node {
    constructor(name = 'node', attrs = {}, children = []) {
        this.name = name;
        this.attrs = { ...attrs };
        this.children = children;
        this.elements = list(this.children);
        this.attributes = {
            GetEnumerator: () => {
                const pairs = Object.entries(this.attrs);
                let idx = -1;
                return {
                    MoveNext: () => ++idx < pairs.length,
                    get Current() { return { Key: pairs[idx][0], Value: pairs[idx][1] }; },
                    Dispose() {}
                };
            }
        };
    }
    GetAttribute(key) { return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null; }
    SetAttribute(key, val) { this.attrs[key] = String(val); }
    ToXMLString() {
        const attrStr = Object.entries(this.attrs).map(([k, v]) => ` ${k}="${v}"`).join('');
        if (!this.children.length) return `<${this.name}${attrStr}/>`;
        return `<${this.name}${attrStr}>${this.children.map(c => c.ToXMLString()).join('')}</${this.name}>`;
    }
}

class Controller {
    constructor() {
        this.name = '';
        this.pages = [];
        this._selected = -1;
        this.homePage = '';
        this.homePageType = 'default';
        this.exported = false;
        this.alias = '';
        this.autoRadioGroupDepth = false;
    }
    GetPages() { return list(this.pages); }
    GetActions() { return list([]); }
    AddPage(name) {
        const p = { id: String(nextPageId++), name, remark: '' };
        this.pages.push(p);
        return p;
    }
    get selectedIndex() { return this._selected; }
    set selectedIndex(value) { this._selected = value; }
    Write() {
        const children = this.pages
            .filter(p => p.remark)
            .map(p => new Node('remark', { page: p.id, value: p.remark }));
        return new Node('controller', {
            name: this.name,
            pages: this.pages.flatMap(p => [p.id, p.name]).join(','),
            selected: String(this._selected),
            homePage: this.homePage,
            homePageType: this.homePageType,
            exported: this.exported ? 'true' : '',
            alias: this.alias
        }, children);
    }
}

function makeObj(type, id, extra = {}) {
    const obj = {
        id,
        name: extra.name || id,
        objectType: type,
        resourceURL: extra.resourceURL || '',
        url: extra.url || '',
        x: extra.x ?? 0,
        y: extra.y ?? 0,
        width: extra.width ?? 100,
        height: extra.height ?? 30,
        pivotX: extra.pivotX ?? 0,
        pivotY: extra.pivotY ?? 0,
        anchor: extra.anchor ?? false,
        scaleX: extra.scaleX ?? 1,
        scaleY: extra.scaleY ?? 1,
        rotation: extra.rotation ?? 0,
        alpha: extra.alpha ?? 1,
        visible: extra.visible ?? true,
        touchable: extra.touchable ?? true,
        grayed: extra.grayed ?? false,
        groupId: extra.groupId || '',
        autoSize: extra.autoSize ?? false,
        useSourceSize: false,
        fill: extra.fill || 'none',
        align: extra.align || 'left',
        verticalAlign: extra.verticalAlign || 'top',
        shrinkOnly: extra.shrinkOnly ?? false,
        bindings: extra.bindings || [],
        SetSize(w, h) { this.width = w; this.height = h; },
        SetXY(x, y) { this.x = x; this.y = y; },
        SetPivot(x, y, a) { this.pivotX = x; this.pivotY = y; this.anchor = a; },
        Write() {
            const attrs = {
                id: this.id,
                name: this.name,
                xy: `${this.x},${this.y}`,
                size: `${this.width},${this.height}`,
                fill: this.fill,
                align: this.align,
                vAlign: this.verticalAlign,
                autoSize: String(this.autoSize),
                shrinkOnly: String(this.shrinkOnly)
            };
            if (this.objectType.toLowerCase() === 'loader3d') {
                attrs.animation = null;
                attrs.skin = null;
            }
            if (this.objectType.toLowerCase() === 'loader') attrs.useResize = String(Boolean(this.useResize));
            if (this.resourceURL) attrs.src = this.resourceURL;
            if (this.url) attrs.url = this.url;
            return new Node(this.objectType, attrs, this.bindings.map(b => new Node(b.name, b.attrs)));
        }
    };
    if (String(type).toLowerCase() === 'loader') obj.useResize = extra.useResize ?? false;
    return obj;
}

let ctx, doc, children, controllers, customProperties, diskRoot, dropRemarkOnSave, nextPageId, nextObjId, insertCalls, selection;

function setup() {
    children = [];
    controllers = [];
    customProperties = [];
    diskRoot = null;
    dropRemarkOnSave = false;
    nextPageId = 0;
    nextObjId = 1;
    insertCalls = [];
    selection = null;

    const items = {
        'ui://pkg/framecomp': { id: 'framecomp', type: 'component', GetURL: () => 'ui://pkg/framecomp', file: 'Frame.xml', owner: { name: 'Pkg', id: 'pkg' } },
        'ui://pkg/iconimg': { id: 'iconimg', type: 'image', GetURL: () => 'ui://pkg/iconimg', file: 'Icon.png', owner: { name: 'Pkg', id: 'pkg' } },
        'ui://pkg/selfdoc': { id: 'selfdoc', type: 'component', GetURL: () => 'ui://pkg/selfdoc', file: 'Root.xml', owner: { name: 'Pkg', id: 'pkg' } },
        'ui://pkg/spineitem': { id: 'spineitem', type: 'spine', GetURL: () => 'ui://pkg/spineitem', file: 'Hero.skel', owner: { name: 'Pkg', id: 'pkg' } },
    };

    const content = {
        resourceURL: 'ui://pkg/selfdoc',
        name: 'Root',
        objectType: 'component',
        get numChildren() { return children.length; },
        GetChildAt: i => children[i],
        controllers: list(controllers),
        AddController(c) { controllers.push(c); c.parent = content; },
        customProperties: list(customProperties),
        Write_editMode() {
            const cNodes = controllers.map(c => {
                const n = c.Write();
                return dropRemarkOnSave ? new Node('controller', n.attrs, n.children.filter(ch => ch.name !== 'remark')) : n;
            });
            const displayList = new Node('displayList', {}, children.map(ch => ch.Write()));
            return new Node('component', { size: '256,256' }, [...cNodes, displayList]);
        }
    };

    doc = {
        content,
        isModified: false,
        savedVersion: 1,
        SetModified(v) { this.isModified = v; },
        RefreshInspectors() {},
        SetSelection(obj) { selection = obj; },
        InsertObject(nativeType, pos, insertIndex) {
            insertCalls.push({ nativeType, x: pos.x, y: pos.y, insertIndex });
            const obj = makeObj(nativeType, `n${nextObjId++}`, { x: pos.x, y: pos.y });
            if (insertIndex >= 0 && insertIndex <= children.length) children.splice(insertIndex, 0, obj);
            else children.push(obj);
            return obj;
        },
        ReplaceSelection(replaceArg) {
            const idx = children.indexOf(selection);
            assert(idx >= 0, 'selection must be a direct child');
            const prev = selection;
            let nextType = replaceArg;
            let resourceURL = '';
            if (replaceArg.startsWith('ui://')) {
                const item = items[replaceArg];
                assert(item, `unknown resource ${replaceArg}`);
                nextType = item.type;
                resourceURL = item.GetURL();
            }
            const replaced = makeObj(nextType, prev.id, {
                name: prev.name,
                resourceURL,
                x: prev.x,
                y: prev.y,
                width: 200, // simulate Editor resetting size on ReplaceSelection to test preserveSize
                height: 200,
                pivotX: prev.pivotX,
                pivotY: prev.pivotY,
                anchor: prev.anchor,
                scaleX: prev.scaleX,
                scaleY: prev.scaleY,
                rotation: prev.rotation,
                alpha: prev.alpha,
                visible: prev.visible,
                touchable: String(nextType).toLowerCase() === 'image' ? false : (String(prev.objectType).toLowerCase() === 'image' ? true : prev.touchable),
                grayed: prev.grayed,
                groupId: prev.groupId,
                bindings: prev.bindings.map(b => ({ name: b.name, attrs: { ...b.attrs } })),
            });
            children[idx] = replaced;
            selection = replaced;
        },
        history: { Undo() { doc.isModified = false; return false; }, Redo() { doc.isModified = false; return false; } },
        Save() {
            const prevDrop = dropRemarkOnSave;
            diskRoot = content.Write_editMode();
            dropRemarkOnSave = prevDrop;
            this.savedVersion++;
            this.isModified = false;
        }
    };

    const app = {
        activeDoc: doc,
        project: {
            GetItemByURL: url => items[url] || null,
            GetPackageByName: () => null,
        }
    };

    class XML {
        constructor(raw) {
            if (raw === '<disk/>') return diskRoot;
            return content.Write_editMode();
        }
    }

    ctx = vm.createContext({
        exports: {},
        console,
        require: () => ({}),
        CS: {
            FairyEditor: {
                App: app,
                FController: Controller,
                FObjectType: { Loader3D: 'loader3D' },
                FPackageItemType: { COMPONENT: 'component', IMAGE: 'image', SPINE: 'spine' },
            },
            FairyGUI: { Utils: { XML } },
            UnityEngine: {
                Application: { runInBackground: false },
                Vector2: function Vector2(x, y) { this.x = x; this.y = y; },
            },
            System: {
                IO: {
                    File: { ReadAllText: () => '<disk/>', Exists: () => false },
                    Directory: {},
                    Path: { Combine: (...p) => p.join('/'), GetDirectoryName: p => p },
                    FileInfo: {},
                    SearchOption: {},
                }
            }
        }
    });

    vm.runInContext(code, ctx);
    ctx.getActiveDocument = () => doc;
    ctx.describeDocument = () => ({ modified: doc.isModified, url: content.resourceURL });
    ctx.resolveItem = ({ url }) => {
        const item = items[url];
        if (!item) throw new Error(`未找到资源：${url}`);
        return item;
    };
    ctx.describeObject = (obj) => ({ id: obj.id, name: obj.name, type: String(obj.objectType).toLowerCase(), x: obj.x, y: obj.y, width: obj.width, height: obj.height });
    ctx.componentXmlNode = (d, target) => {
        if (target === d.content) return diskRoot;
        const dl = diskRoot.children.find(n => n.name === 'displayList');
        return dl.children.find(n => n.GetAttribute('id') === target.id);
    };
    ctx.editorDocumentSnapshot = () => '<editor/>';
}

const call = (action, params = {}) => ctx.handleCommand({ action, params });
const tests = [];
function test(name, fn) { tests.push([name, fn]); }

test('create_object creates native loader3D with geometry and saves cleanly', () => {
    const res = call('create_object', { objectType: 'loader3d', name: 'SpineProfileFrame', x: 10, y: 20, width: 256, height: 256, save: true });
    assert.equal(insertCalls[0].nativeType, 'loader3D');
    assert.equal(res.after.type, 'loader3d');
    assert.equal(res.after.name, 'SpineProfileFrame');
    assert.equal(res.after.width, 256);
    assert.equal(res.persisted, true);
});

test('create_object accepts mixed-case Loader3D and supports apply_batch validation', () => {
    const res = call('create_object', { objectType: 'Loader3D', name: 'Spine2', width: 120, height: 120 });
    assert.equal(insertCalls[0].nativeType, 'loader3D');
    assert.equal(res.after.type, 'loader3d');
    assert.doesNotThrow(() => ctx.validateBatch({ operations: [{ action: 'create_object', params: { objectType: 'loader3d', name: 'BatchSpine' }, ref: 'sp' }] }, doc));
});

test('get_loader and set_loader support loader3d layout and reject useResize', () => {
    const created = call('create_object', { objectType: 'loader3d', name: 'SpineNode', width: 256, height: 256 });
    const id = created.after.id;
    const before = call('get_loader', { target: { id } });
    assert.equal(before.settings.fill, 'none');
    assert.equal('useResize' in before.settings, false);
    const updated = call('set_loader', { target: { id }, settings: { fill: 'scale', align: 'center', vAlign: 'middle', shrinkOnly: true }, save: true });
    assert.equal(updated.after.fill, 'scale');
    assert.equal(updated.after.align, 'center');
    assert.equal(updated.after.vAlign, 'middle');
    assert.equal(updated.after.shrinkOnly, true);
    assert.equal(updated.persisted, true);
    assert.throws(() => call('set_loader', { target: { id }, settings: { useResize: true } }), /未知字段/);
});

test('controller page remarks round-trip across create, add, set_controller_properties and XML save', () => {
    const created = call('create_controller', { name: 'ResType', pages: ['Default', 'Spine'], pageRemarks: ['图片或组件', 'Spine 动画'], save: true });
    assert.equal(created.persisted, true);
    assert.deepEqual(Array.from(created.after.pages.map(p => p.remark)), ['图片或组件', 'Spine 动画']);

    const added = call('add_controller_page', { controllerName: 'ResType', name: 'Extra', remark: '扩展页', save: true });
    assert.equal(added.persisted, true);
    assert.equal(added.after.pages[2].remark, '扩展页');

    const page0Id = added.after.pages[0].id;
    const page1Id = added.after.pages[1].id;
    const updated = call('set_controller_properties', { controllerName: 'ResType', settings: { alias: '资源类型', pageRemarks: { [page0Id]: '静态图或组件', [page1Id]: '' } }, save: true });
    assert.equal(updated.persisted, true);
    assert.equal(updated.after.alias, '资源类型');
    assert.equal(updated.after.pages[0].remark, '静态图或组件');
    assert.equal(updated.after.pages[1].remark, '');
});

test('controller page remarks reject invalid values, unknown pageId and unpersisted disk XML', () => {
    assert.throws(() => call('create_controller', { name: 'Bad', pages: ['A'], pageRemarks: ['r1', 'r2'] }), e => e.code === 'invalid_argument');
    assert.throws(() => call('create_controller', { name: 'Bad2', pages: ['A'], pageRemarks: ['bad\nline'] }), e => e.code === 'invalid_argument');
    call('create_controller', { name: 'C1', pages: ['A'] });
    assert.throws(() => call('add_controller_page', { controllerName: 'C1', name: 'B', remark: 'x\tx' }), e => e.code === 'invalid_argument');
    assert.throws(() => call('set_controller_properties', { controllerName: 'C1', settings: { pageRemarks: { missing: 'note' } } }), e => e.code === 'page_not_found');
    assert.throws(() => call('set_controller_properties', { controllerName: 'C1', settings: { pageRemarks: {} } }), e => e.code === 'invalid_argument');

    // No-op remark preserves existing undo stack
    vm.runInContext('agentUndoStack.push({sentinel:true})', ctx);
    const noop = call('set_controller_properties', { controllerName: 'C1', settings: { pageRemarks: { [controllers[0].pages[0].id]: '' } } });
    assert.equal(noop.changed, false);
    assert.equal(vm.runInContext('agentUndoStack.length', ctx), 1);

    // If disk XML drops <remark>, finishControllerWrite must fail persistence verification
    const origSave = doc.Save.bind(doc);
    doc.Save = () => {
        dropRemarkOnSave = true;
        origSave();
        dropRemarkOnSave = false;
    };
    assert.throws(() => call('add_controller_page', { controllerName: 'C1', name: 'WithRemark', remark: '备注', save: true }), e => e.code === 'persistence_failed');
});

test('convert_object converts loader to component preserving ID, childIndex, outer geometry, bindings and warns on customProperties', () => {
    const bg = makeObj('image', 'n0', { name: 'Bg', resourceURL: 'ui://pkg/iconimg' });
    const frame = makeObj('loader', 'n17_lk0z', {
        name: 'ProfileFrame',
        url: 'ui://pkg/iconimg',
        x: -13,
        y: -11,
        width: 256,
        height: 256,
        bindings: [{ name: 'gearDisplay', attrs: { controller: 'ResType', pages: '0' } }],
    });
    const label = makeObj('text', 'n20', { name: 'Label' });
    children.push(bg, frame, label);
    customProperties.push({ target: 'ProfileFrame', propertyId: 1, label: '头像框' });

    const res = call('convert_object', { target: { id: 'n17_lk0z' }, targetResourceURL: 'ui://pkg/framecomp', save: true });
    assert.equal(res.changed, true);
    assert.equal(res.persisted, true);
    assert.equal(res.before.objectType, 'loader');
    assert.equal(res.after.objectType, 'component');
    assert.equal(res.after.resourceURL, 'ui://pkg/framecomp');
    assert.equal(res.after.outer.id, 'n17_lk0z');
    assert.equal(res.after.childIndex, 1);
    assert.equal(res.after.outer.width, 256);
    assert.equal(res.after.outer.height, 256);
    assert.deepEqual(res.after.bindings, res.before.bindings);
    assert.equal(res.affectedCustomProperties.length, 1);
    assert.equal(res.warnings.length, 1);
});

test('convert_object supports loader3d target, preserveSize=false, idempotent no-op, validation and publish block', () => {
    const node = makeObj('loader', 'n1', { name: 'Avatar', width: 128, height: 128 });
    children.push(node);

    // Mutually exclusive targets & unsupported resource types
    assert.throws(() => call('convert_object', { target: { id: 'n1' } }), e => e.code === 'invalid_argument');
    assert.throws(() => call('convert_object', { target: { id: 'n1' }, targetResourceURL: 'ui://pkg/framecomp', targetType: 'loader3d' }), e => e.code === 'invalid_argument');
    assert.throws(() => call('convert_object', { target: { id: 'n1' }, targetResourceURL: 'ui://pkg/selfdoc' }), e => e.code === 'invalid_argument');
    assert.throws(() => call('convert_object', { target: { id: 'n1' }, targetResourceURL: 'ui://pkg/spineitem' }), e => e.code === 'invalid_argument');
    assert.throws(() => call('convert_object', { target: { id: 'n1' }, targetType: 'text' }), e => e.code === 'invalid_argument');

    // No-op loader -> loader keeps undo stack
    vm.runInContext('agentUndoStack.push({sentinel:true})', ctx);
    const noop = call('convert_object', { target: { id: 'n1' }, targetType: 'loader' });
    assert.equal(noop.changed, false);
    assert.equal(vm.runInContext('agentUndoStack.length', ctx), 1);

    // Convert loader -> loader3d with preserveSize=false adopts Editor default size (200x200 in mock)
    const to3d = call('convert_object', { target: { id: 'n1' }, targetType: 'loader3d', preserveSize: false });
    assert.equal(to3d.changed, true);
    assert.equal(to3d.after.objectType, 'loader3d');
    assert.equal(to3d.after.outer.width, 200);
    assert.equal(to3d.after.outer.height, 200);

    // Image (touchable=false) -> Component (touchable=true) should preserve all other outer attributes
    const img = makeObj('image', 'n9', { name: 'BgImg', resourceURL: 'ui://pkg/iconimg', width: 64, height: 64, touchable: false });
    children.push(img);
    const imgToComp = call('convert_object', { target: { id: 'n9' }, targetResourceURL: 'ui://pkg/framecomp', save: true });
    assert.equal(imgToComp.changed, true);
    assert.equal(imgToComp.persisted, true);
    assert.equal(imgToComp.before.outer.touchable, false);
    assert.equal(imgToComp.after.outer.touchable, true);
    assert.equal(imgToComp.after.outer.width, 64);

    // Blocked while publishing
    vm.runInContext('publishInProgress = true', ctx);
    assert.throws(() => call('convert_object', { target: { id: 'n1' }, targetType: 'loader' }), /发布进行中/);
    vm.runInContext('publishInProgress = false', ctx);
});

let failed = 0;
for (const [name, fn] of tests) {
    try {
        setup();
        fn();
        console.log('PASS', name);
    } catch (err) {
        failed++;
        console.error('FAIL', name, err);
    }
}
if (failed) process.exitCode = 1;
else console.log(`${tests.length} object extension host cases passed`);
