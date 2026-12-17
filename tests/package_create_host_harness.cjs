// Execute compiled plugin/main.js against a minimal FairyGUI host for v0.21.3 create_package.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const code = fs.readFileSync(path.join(__dirname, '../plugin/main.js'), 'utf8').split('App.add_onUpdate(onUpdate);')[0];
const list = arr => ({
    get Count() { return arr.length; },
    get_Item(i) { return arr[i]; }
});

class XmlNode {
    constructor(name = 'node', attrs = {}, children = []) {
        this.name = name;
        this.attrs = { ...attrs };
        this.children = children;
        this.elements = list(this.children);
    }
    GetAttribute(key) { return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null; }
    GetNode(tag) { return this.children.find(c => c.name === tag) || null; }
}

function parseSimpleXml(text) {
    const m = /<packageDescription\s+id="([^"]*)"/.exec(String(text || ''));
    if (m) return new XmlNode('packageDescription', { id: m[1] }, [new XmlNode('resources', {}, [])]);
    return new XmlNode('invalid', {}, []);
}

function makeHarness() {
    const files = new Map();
    const dirs = new Set();
    let nextPkgId = 1;
    let dropXmlOnSave = false;
    let projectSaveCount = 0;

    const keyOf = p => path.resolve(p).toLowerCase();
    const putFile = (p, content) => {
        const full = path.resolve(p);
        dirs.add(keyOf(path.dirname(full)));
        files.set(keyOf(full), { path: full, content });
    };
    const putDir = p => dirs.add(keyOf(p));
    const hasFile = p => files.has(keyOf(p));
    const hasDir = p => dirs.has(keyOf(p));

    const assetsPath = path.resolve('C:/MockUI/assets');
    putDir(assetsPath);

    const packages = [];

    function makePackage(id, name) {
        const basePath = path.join(assetsPath, name);
        putDir(basePath);
        const pkg = {
            id,
            name,
            basePath,
            opened: false,
            changed: false,
            saveCount: 0,
            items: list([]),
            EnsureOpen() { this.opened = true; },
            SetChanged() { this.changed = true; },
            Save() {
                this.saveCount++;
                this.changed = false;
                if (dropXmlOnSave) return;
                putFile(
                    path.join(this.basePath, 'package.xml'),
                    `<?xml version="1.0" encoding="utf-8"?>\n<packageDescription id="${this.id}">\n  <resources/>\n</packageDescription>`
                );
            }
        };
        return pkg;
    }

    const existing = makePackage('pkg001', 'CommonPkg');
    existing.EnsureOpen();
    existing.Save();
    packages.push(existing);

    // 未登记但磁盘残留的目录
    putDir(path.join(assetsPath, 'OrphanDir'));
    putDir(path.join(assetsPath, 'CommonPkg_1'));

    const project = {
        id: 'proj1',
        name: 'MockProject',
        type: 'Unity',
        versionCode: 500,
        opened: true,
        basePath: path.resolve('C:/MockUI'),
        assetsPath,
        settingsPath: path.resolve('C:/MockUI/settings'),
        activeBranch: '',
        allPackages: list(packages),
        SetChanged() {},
        Save() { projectSaveCount++; },
        GetPackage(id) { return packages.find(p => p.id === id) || null; },
        GetPackageByName(name) { return packages.find(p => p.name === name) || null; },
        CreatePackage(newName) {
            const pkg = makePackage(`newpkg${nextPkgId++}`, newName);
            packages.push(pkg);
            if (!dropXmlOnSave) pkg.Save();
            return pkg;
        }
    };

    const App = {
        project,
        activeDoc: null,
        docView: { FindDocument: () => null, HasUnsavedDocuments: () => false },
        consoleView: { Log() {}, LogError() {} },
        pluginManager: { allPlugins: list([]) },
        add_onUpdate() {},
        add_onProjectOpened() {},
        add_onProjectClosed() {}
    };

    const FProject = {
        ValidateName(name) {
            if (name === 'ReservedBad') return 'ReservedBad_sanitized';
            return name;
        }
    };

    const sandbox = {
        exports: {},
        require: name => {
            if (name === 'puerts') return { $generic: () => function () {}, $typeof: x => x, $promise: p => Promise.resolve(p) };
            throw new Error(`Unexpected require: ${name}`);
        },
        CS: {
            UnityEngine: { Application: { runInBackground: false }, Vector2: function (x, y) { this.x = x; this.y = y; } },
            FairyGUI: { Utils: { XML: function (text) { return parseSimpleXml(text); } } },
            System: {
                Array: { CreateInstance: () => ({ SetValue() {} }) },
                String: {},
                IO: {
                    Path: {
                        DirectorySeparatorChar: '\\',
                        Combine: (...parts) => path.join(...parts),
                        GetFullPath: p => path.resolve(p),
                        GetDirectoryName: p => path.dirname(p),
                        GetExtension: p => path.extname(p),
                        GetFileName: p => path.basename(p),
                        GetFileNameWithoutExtension: p => path.basename(p, path.extname(p)),
                        IsPathRooted: p => path.isAbsolute(p)
                    },
                    File: {
                        Exists: p => hasFile(p),
                        ReadAllText: p => {
                            if (!hasFile(p)) throw new Error(`File not found: ${p}`);
                            return files.get(keyOf(p)).content;
                        },
                        WriteAllText: (p, text) => putFile(p, text),
                        Delete: p => files.delete(keyOf(p)),
                        Move: (src, dst) => {
                            const data = files.get(keyOf(src)).content;
                            files.delete(keyOf(src));
                            putFile(dst, data);
                        }
                    },
                    Directory: {
                        Exists: p => hasDir(p),
                        CreateDirectory: p => putDir(p),
                        GetFiles: () => ({ Length: 0, GetValue: () => '' })
                    },
                    FileInfo: function () {},
                    SearchOption: { AllDirectories: 1 }
                }
            },
            FairyEditor: {
                App,
                FProject,
                FPackageItemType: { IMAGE: 'image', COMPONENT: 'component', FOLDER: 'folder' }
            }
        },
        console, Date, JSON, Math, Number, Object, Array, String, Boolean, Error, Set, WeakMap, Promise, Uint8Array, DataView, RegExp, isFinite
    };

    const ctx = vm.createContext(sandbox);
    vm.runInContext(code, ctx);
    return {
        ctx,
        packages,
        hasFile,
        hasDir,
        setDropXmlOnSave(v) { dropXmlOnSave = v; },
        getProjectSaveCount() { return projectSaveCount; },
        call(action, params) { return ctx.handleCommand({ id: 'req-1', action, params, protocolVersion: '2.0' }); }
    };
}

// 1. 正常创建包并保存回读 package.xml
{
    const h = makeHarness();
    const res = h.call('create_package', { packageName: 'BattleUI' });
    assert.equal(res.operation, 'created');
    assert.equal(res.requestedName, 'BattleUI');
    assert.equal(res.actualName, 'BattleUI');
    assert.equal(res.autoRenamed, false);
    assert.equal(res.created, true);
    assert.equal(res.changed, true);
    assert.equal(res.saved, true);
    assert.equal(res.persisted, true);
    assert.equal(res.diskWrite, true);
    assert.equal(res.undoable, false);
    assert.equal(res.package.name, 'BattleUI');
    assert.equal(res.package.opened, true);
    assert.equal(h.getProjectSaveCount(), 1);
    assert.equal(h.hasFile(res.packageXmlPath), true);
}

// 2. 大小写冲突 error 拒绝、reuse 幂等复用、auto_rename 跳过已占用磁盘目录 CommonPkg_1 生成 CommonPkg_2
{
    const h = makeHarness();
    assert.throws(
        () => h.call('create_package', { packageName: 'commonpkg', conflictPolicy: 'error' }),
        err => err.code === 'package_conflict'
    );

    const reused = h.call('create_package', { packageName: 'commonpkg', conflictPolicy: 'reuse' });
    assert.equal(reused.operation, 'reused');
    assert.equal(reused.actualName, 'CommonPkg');
    assert.equal(reused.created, false);
    assert.equal(reused.changed, false);
    assert.equal(reused.diskWrite, false);
    assert.equal(reused.persisted, true);

    const renamed = h.call('create_package', { packageName: 'CommonPkg', conflictPolicy: 'auto_rename' });
    assert.equal(renamed.operation, 'created');
    assert.equal(renamed.actualName, 'CommonPkg_2');
    assert.equal(renamed.autoRenamed, true);
}

// 3. 磁盘残留目录冲突：error/reuse 拒绝，auto_rename 自动改名
{
    const h = makeHarness();
    assert.throws(
        () => h.call('create_package', { packageName: 'OrphanDir', conflictPolicy: 'error' }),
        err => err.code === 'package_conflict'
    );
    assert.throws(
        () => h.call('create_package', { packageName: 'OrphanDir', conflictPolicy: 'reuse' }),
        err => err.code === 'package_conflict'
    );
    const renamed = h.call('create_package', { packageName: 'OrphanDir', conflictPolicy: 'auto_rename' });
    assert.equal(renamed.actualName, 'OrphanDir_1');
}

// 4. 非法名称、首尾空白、宿主 ValidateName 拒绝、发布期间阻塞、持久化失败不伪报
{
    const h = makeHarness();
    assert.throws(() => h.call('create_package', { packageName: '' }), /不能为空/);
    assert.throws(() => h.call('create_package', { packageName: ' BadName ' }), /首尾空白/);
    assert.throws(() => h.call('create_package', { packageName: 'A/B' }), /非法字符/);
    assert.throws(() => h.call('create_package', { packageName: 'ReservedBad' }), /无效的 FairyGUI 包名/);
    assert.throws(() => h.call('create_package', { packageName: 'Ok', unknownField: 1 }), /未知字段/);

    vm.runInContext('publishInProgress = true;', h.ctx);
    assert.throws(() => h.call('create_package', { packageName: 'BlockedPkg' }), /发布进行中/);
    vm.runInContext('publishInProgress = false;', h.ctx);

    h.setDropXmlOnSave(true);
    assert.throws(
        () => h.call('create_package', { packageName: 'BrokenPersist', save: true }),
        err => err.code === 'persistence_failed' && err.details && err.details.mutationMayHaveOccurred === true
    );
}

console.log('package_create_host_harness: all assertions passed');
