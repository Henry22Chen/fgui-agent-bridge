// import_spine、reload_package 与独立 Spine 包围盒算法宿主模拟回归；真实行为另做 Editor 实机验证。
const fs = require('fs');
const os = require('os');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const code = fs.readFileSync(path.join(__dirname, '../plugin/main.js'), 'utf8').split('App.add_onUpdate(onUpdate);')[0];

function makeSkelHeader({ version = '4.2.43', x = -50, y = -20, width = 200.4, height = 300.6 } = {}) {
    const bytes = Buffer.alloc(8 + 1 + version.length + 16);
    bytes[8] = version.length + 1;
    bytes.write(version, 9);
    [x, y, width, height].forEach((val, idx) => bytes.writeFloatBE(val, 9 + version.length + idx * 4));
    return bytes;
}

function makeList(arr) {
    return {
        get Count() { return arr.length; },
        get_Item(i) { return arr[i]; },
        _arr: arr
    };
}

function createHarness() {
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'fgui-spine-harness-'));
    const projectBase = path.join(tmpRoot, 'UIProject');
    const assetsBase = path.join(projectBase, 'assets');
    const pkgBase = path.join(assetsBase, 'SpinePkg');
    fs.mkdirSync(pkgBase, { recursive: true });

    const eventListeners = new Map();
    const events = {
        ProjectRefreshStart: 'ProjectRefreshStart',
        ProjectRefreshEnd: 'ProjectRefreshEnd',
        PackageReloaded: 'PackageReloaded'
    };

    let nextId = 1;
    let dirtyDocs = false;
    let refreshHook = null;
    let unloadedIds = [];

    function makeFolder(pkg, folderPath, name, isRoot = false) {
        const children = [];
        return {
            id: isRoot ? '' : `fld${nextId++}`,
            owner: pkg,
            type: 'folder',
            name,
            fileName: name,
            path: folderPath,
            isRoot,
            children: makeList(children),
            _children: children
        };
    }

    function createPackage(pkgName, pkgId = 'pkg001') {
        const basePath = path.join(assetsBase, pkgName);
        fs.mkdirSync(basePath, { recursive: true });
        const items = [];
        const pkg = {
            id: pkgId,
            name: pkgName,
            basePath,
            opened: true,
            items: makeList(items),
            _items: items,
            saves: 0,
            EnsureOpen() {},
            SetChanged() {},
            Save() {
                pkg.saves++;
                const lines = ['<?xml version="1.0" encoding="utf-8"?>', `<packageDescription id="${pkg.id}">`, '  <resources>'];
                for (const it of items) {
                    if (it.type === 'folder') continue;
                    if (it.type === 'spine') {
                        const a = it.GetAsset();
                        lines.push(`    <spine id="${it.id}" name="${it.fileName}" path="${it.path}" exported="${it.exported ? 'true' : 'false'}" width="${it.width}" height="${it.height}" anchor="${a.anchorX},${a.anchorY}" pma="${a.pma ? 'true' : 'false'}"/>`);
                    } else if (it.type === 'image') {
                        lines.push(`    <image id="${it.id}" name="${it.fileName}" path="${it.path}"/>`);
                    } else {
                        lines.push(`    <misc id="${it.id}" name="${it.fileName}" path="${it.path}"/>`);
                    }
                }
                lines.push('  </resources>', '</packageDescription>');
                fs.writeFileSync(path.join(basePath, 'package.xml'), lines.join('\n'), 'utf8');
            },
            GetItemByPath(p) {
                const norm = p.replace(/\\/g, '/');
                if (norm === '/') return pkg.rootItem;
                const clean = norm.replace(/^\/+|\/+$/g, '');
                const parts = clean.split('/');
                let cur = pkg.rootItem;
                for (const part of parts) {
                    const found = cur._children.find(c => c.type === 'folder' && c.name.toLowerCase() === part.toLowerCase());
                    if (!found) return null;
                    cur = found;
                }
                return cur;
            },
            EnsurePathExists(p) {
                const clean = p.replace(/^\/+|\/+$/g, '');
                if (!clean) return pkg.rootItem;
                const parts = clean.split('/');
                let cur = pkg.rootItem;
                let acc = '/';
                for (const part of parts) {
                    let found = cur._children.find(c => c.type === 'folder' && c.name.toLowerCase() === part.toLowerCase());
                    if (!found) {
                        found = makeFolder(pkg, acc, part, false);
                        cur._children.push(found);
                        items.push(found);
                    }
                    acc += `${part}/`;
                    cur = found;
                }
                return cur;
            },
            GetItemByFileName(folder, fileName) {
                const target = String(fileName || '').toLowerCase();
                return folder._children.find(c => String(c.fileName || c.name).toLowerCase() === target) || null;
            },
            GetItemByName(folder, name) {
                const target = String(name || '').toLowerCase();
                return folder._children.find(c => String(c.name || '').toLowerCase() === target) || null;
            },
            ImportResource(sourceFile, toPath, resName) {
                const folder = pkg.EnsurePathExists(toPath);
                const relDir = toPath === '/' ? '' : toPath.replace(/^\/+|\/+$/g, '');
                const diskDir = relDir ? path.join(basePath, relDir) : basePath;
                fs.mkdirSync(diskDir, { recursive: true });

                const ext = path.extname(resName).toLowerCase();
                const base = path.basename(resName, ext);
                const addDiskItem = (src, fileName, type) => {
                    const relFile = relDir ? `${relDir}/${fileName}` : fileName;
                    fs.copyFileSync(src, path.join(basePath, relFile));
                    const asset = type === 'spine' ? { anchorX: 100, anchorY: 100, pma: true } : {};
                    const item = {
                        id: `it${nextId++}`,
                        owner: pkg,
                        parent: folder,
                        type,
                        name: type === 'spine' ? path.basename(fileName, path.extname(fileName)) : path.basename(fileName, path.extname(fileName)),
                        fileName,
                        file: relFile,
                        path: toPath,
                        width: 100,
                        height: 100,
                        exported: false,
                        GetURL() { return `ui://${pkg.id}${this.id}`; },
                        GetAsset() { return asset; },
                        SetChanged() {},
                        UnloadAsset() { unloadedIds.push(this.id); }
                    };
                    folder._children.push(item);
                    items.push(item);
                    return item;
                };

                if (ext === '.skel' || ext === '.json') {
                    const srcDir = path.dirname(sourceFile);
                    const atlasSrc = path.join(srcDir, `${base}.atlas.txt`);
                    if (fs.existsSync(atlasSrc)) {
                        addDiskItem(atlasSrc, `${base}.atlas.txt`, 'misc');
                        const atlasLines = fs.readFileSync(atlasSrc, 'utf8').split(/\r?\n/);
                        let expect = true;
                        for (const line of atlasLines) {
                            const t = line.trim();
                            if (!t) { expect = true; continue; }
                            if (expect) {
                                expect = false;
                                if (!line.startsWith(' ') && !line.startsWith('\t') && !t.includes(':')) {
                                    const texSrc = path.join(srcDir, t);
                                    if (fs.existsSync(texSrc)) addDiskItem(texSrc, t, 'image');
                                }
                            }
                        }
                    }
                    const spineItem = addDiskItem(sourceFile, resName, 'spine');
                    return Promise.resolve(spineItem);
                }
                const imgItem = addDiskItem(sourceFile, resName, 'image');
                return Promise.resolve(imgItem);
            }
        };
        pkg.rootItem = makeFolder(pkg, '/', '', true);
        pkg.Save();
        return pkg;
    }

    const packages = [createPackage('SpinePkg', 'pkg001')];

    const project = {
        id: 'proj1',
        name: 'TestProj',
        opened: true,
        basePath: projectBase,
        assetsPath: assetsBase,
        allPackages: makeList(packages),
        SetChanged() {},
        GetPackage(id) { return packages.find(p => p.id === id) || null; },
        GetPackageByName(name) { return packages.find(p => p.name.toLowerCase() === String(name).toLowerCase()) || null; }
    };

    const app = {
        project,
        docView: { HasUnsavedDocuments: () => dirtyDocs },
        consoleView: { LogError() {} },
        On(evt, fn) {
            if (!eventListeners.has(evt)) eventListeners.set(evt, []);
            eventListeners.get(evt).push(fn);
        },
        Off(evt, fn) {
            const list = eventListeners.get(evt);
            if (!list) return;
            const idx = list.indexOf(fn);
            if (idx >= 0) list.splice(idx, 1);
        },
        Dispatch(evt, data) {
            const list = (eventListeners.get(evt) || []).slice();
            for (const fn of list) fn({ data });
        },
        RefreshProject() {
            if (refreshHook) refreshHook(app, packages, createPackage);
        }
    };

    class MockXMLNode {
        constructor(name, attrs, children = []) {
            this.name = name;
            this._attrs = attrs;
            this.elements = makeList(children);
        }
        GetAttribute(k) { return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null; }
        GetNode(n) { return this.elements._arr.find(c => c.name === n) || null; }
    }
    class MockXML {
        constructor(text) {
            const children = [];
            const re = /<(spine|image|misc|component)\s+([^>]+?)\/>/g;
            let m;
            while ((m = re.exec(text))) {
                const attrs = {};
                const attrRe = /(\w+)="([^"]*)"/g;
                let a;
                while ((a = attrRe.exec(m[2]))) attrs[a[1]] = a[2];
                children.push(new MockXMLNode(m[1], attrs));
            }
            this._root = new MockXMLNode('packageDescription', {}, [new MockXMLNode('resources', {}, children)]);
        }
        GetNode(n) { return this._root.GetNode(n); }
    }

    const File = {
        Exists: p => fs.existsSync(p),
        ReadAllText: p => fs.readFileSync(p, 'utf8'),
        WriteAllText: (p, content) => fs.writeFileSync(p, content, 'utf8'),
        Copy: (s, d, overwrite) => fs.copyFileSync(s, d),
        Delete: p => { if (fs.existsSync(p)) fs.unlinkSync(p); },
        OpenRead(p) {
            const buf = fs.readFileSync(p);
            let i = 0;
            return { ReadByte: () => i < buf.length ? buf[i++] : -1, Dispose() {} };
        }
    };
    const Directory = {
        Exists: p => fs.existsSync(p),
        CreateDirectory: p => fs.mkdirSync(p, { recursive: true }),
        Delete: (p, recursive) => fs.rmSync(p, { recursive: Boolean(recursive), force: true })
    };
    const Path = {
        IsPathRooted: p => path.isAbsolute(p),
        GetFullPath: p => path.resolve(p),
        GetDirectoryName: p => path.dirname(p),
        GetFileName: p => path.basename(p),
        GetFileNameWithoutExtension: p => path.basename(p, path.extname(p)),
        GetExtension: p => path.extname(p),
        Combine: (a, b) => path.join(a, b),
        GetTempPath: () => tmpRoot,
        GetRandomFileName: () => `rnd${Math.random().toString(36).slice(2, 10)}`
    };

    const ctx = vm.createContext({
        exports: {},
        require: mod => mod === 'puerts' ? { $promise: p => Promise.resolve(p) } : {},
        console,
        CS: {
            FairyEditor: {
                App: app,
                EditorEvents: events,
                FPackageItemType: { FOLDER: 'folder', IMAGE: 'image', SPINE: 'spine', MISC: 'misc', SOUND: 'sound', FONT: 'font', COMPONENT: 'component' }
            },
            FairyGUI: { Utils: { XML: MockXML } },
            UnityEngine: { Application: { runInBackground: false } },
            System: { IO: { File, Directory, Path, FileInfo: {}, SearchOption: {} } }
        }
    });
    vm.runInContext(code, ctx);

    return {
        tmpRoot,
        ctx,
        app,
        pkg: packages[0],
        packages,
        createPackage,
        setDirty(v) { dirtyDocs = v; },
        setRefreshHook(fn) { refreshHook = fn; },
        getUnloadedIds() { return unloadedIds.slice(); },
        clearUnloadedIds() { unloadedIds = []; },
        cleanup() { fs.rmSync(tmpRoot, { recursive: true, force: true }); }
    };
}

function writeSpineSource(dir, baseName, { ext = '.skel', skelBytes = makeSkelHeader(), jsonData = null, pages = [`${baseName}.png`], atlasExt = '.atlas.txt' } = {}) {
    fs.mkdirSync(dir, { recursive: true });
    const skelPath = path.join(dir, `${baseName}${ext}`);
    if (ext === '.json') {
        fs.writeFileSync(skelPath, JSON.stringify(jsonData || { skeleton: { spine: '4.2.43', x: -30, y: -40, width: 120.4, height: 180.6 } }), 'utf8');
    } else {
        fs.writeFileSync(skelPath, skelBytes);
    }
    const atlasBlocks = pages.map(p => `\n${p}\nsize: 256,256\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\npart\n  xy: 0, 0\n  size: 16, 16`);
    const atlasPath = path.join(dir, `${baseName}${atlasExt}`);
    fs.writeFileSync(atlasPath, atlasBlocks.join('\n'), 'utf8');
    const texPaths = pages.map(p => {
        const tp = path.join(dir, p);
        fs.writeFileSync(tp, Buffer.from(`PNG_${p}`));
        return tp;
    });
    return { skelPath, atlasPath, texPaths };
}

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

test('import_spine imports .skel + .atlas.txt + .png, fixes bounds/anchor, saves package.xml and cleans temp dir', async () => {
    const h = createHarness();
    try {
        const srcDir = path.join(h.tmpRoot, 'src1');
        const { skelPath } = writeSpineSource(srcDir, 'hero');
        const res = await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: skelPath, folderPath: 'Role/Hero' }
        });
        assert.equal(res.operation, 'imported');
        assert.equal(res.actualName, 'hero');
        assert.equal(res.saved, true);
        assert.equal(res.persisted, true);
        assert.equal(res.spineFix.persisted, true);
        assert.equal(res.spineFix.after.width, 200);
        assert.equal(res.spineFix.after.height, 301);
        assert.equal(res.spineFix.after.pma, false);
        assert.equal(res.relatedItems.length, 2);
        const xmlText = fs.readFileSync(path.join(h.pkg.basePath, 'package.xml'), 'utf8');
        assert.ok(xmlText.includes('name="hero.skel"'));
        assert.ok(xmlText.includes('pma="false"'));
        const leftoverTemps = fs.readdirSync(h.tmpRoot).filter(n => n.startsWith('fgui-agent-spine-'));
        assert.equal(leftoverTemps.length, 0);
    } finally { h.cleanup(); }
});

test('import_spine normalizes .skel.bytes to .skel and supports .json with multi-page atlas + custom resourceName', async () => {
    const h = createHarness();
    try {
        const srcDir = path.join(h.tmpRoot, 'src2');
        const bin = writeSpineSource(srcDir, 'pet', { ext: '.skel.bytes' });
        const r1 = await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: bin.skelPath, folderPath: 'Pets' }
        });
        assert.equal(r1.operation, 'imported');
        assert.ok(String(r1.item.file).endsWith('pet.skel'));
        assert.equal(r1.spineFix.format, 'binary');

        const jsonSrc = writeSpineSource(srcDir, 'boss', {
            ext: '.json',
            pages: ['boss.png', 'boss2.png']
        });
        const r2 = await h.ctx.handleCommand({
            action: 'import_spine',
            params: {
                packageName: 'SpinePkg',
                sourcePath: jsonSrc.skelPath,
                folderPath: 'Boss',
                resourceName: 'BossRenamed'
            }
        });
        assert.equal(r2.operation, 'imported');
        assert.equal(r2.actualName, 'BossRenamed');
        assert.equal(r2.spineFix.format, 'json');
        assert.equal(r2.spineFix.after.width, 120);
        assert.equal(r2.spineFix.after.height, 181);
        assert.equal(r2.relatedItems.length, 3);
        const importedAtlasText = fs.readFileSync(path.join(h.pkg.basePath, 'Boss', 'BossRenamed.atlas.txt'), 'utf8');
        assert.ok(importedAtlasText.includes('BossRenamed.png'));
        assert.ok(importedAtlasText.includes('BossRenamed_2.png'));
        assert.ok(!importedAtlasText.includes('boss2.png'));
    } finally { h.cleanup(); }
});

test('import_spine handles conflict policies: error, auto_rename and replace preserving itemId', async () => {
    const h = createHarness();
    try {
        const srcDir = path.join(h.tmpRoot, 'src3');
        const v1 = writeSpineSource(srcDir, 'flower', { skelBytes: makeSkelHeader({ width: 100, height: 100, x: -50, y: -50 }) });
        const first = await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: v1.skelPath, folderPath: 'Flowers' }
        });
        const originalId = first.item.id;

        // error policy rejects conflict
        await assert.rejects(
            () => h.ctx.handleCommand({
                action: 'import_spine',
                params: { packageName: 'SpinePkg', sourcePath: v1.skelPath, folderPath: 'Flowers', conflictPolicy: 'error' }
            }),
            err => err.code === 'resource_conflict'
        );

        // auto_rename imports flower_1 with rewritten atlas
        const renamed = await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: v1.skelPath, folderPath: 'Flowers', conflictPolicy: 'auto_rename' }
        });
        assert.equal(renamed.actualName, 'flower_1');
        assert.equal(renamed.autoRenamed, true);
        const renamedAtlas = fs.readFileSync(path.join(h.pkg.basePath, 'Flowers', 'flower_1.atlas.txt'), 'utf8');
        assert.ok(renamedAtlas.includes('flower_1.png'));

        // replace rejects dirty documents
        h.setDirty(true);
        await assert.rejects(
            () => h.ctx.handleCommand({
                action: 'import_spine',
                params: { packageName: 'SpinePkg', sourcePath: v1.skelPath, folderPath: 'Flowers', conflictPolicy: 'replace' }
            }),
            err => err.code === 'document_dirty'
        );
        h.setDirty(false);

        // replace overwrites in-place, preserves itemId, recalculates new bounds, and triggers refresh
        let refreshed = false;
        h.setRefreshHook((app) => {
            refreshed = true;
            app.Dispatch('ProjectRefreshStart');
            app.Dispatch('ProjectRefreshEnd');
        });
        const v2Dir = path.join(h.tmpRoot, 'src3_v2');
        const v2 = writeSpineSource(v2Dir, 'flower', { skelBytes: makeSkelHeader({ width: 320, height: 240, x: -160, y: -120 }) });
        const replaced = await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: v2.skelPath, folderPath: 'Flowers', conflictPolicy: 'replace' }
        });
        assert.equal(replaced.operation, 'replaced');
        assert.equal(replaced.item.id, originalId);
        assert.equal(replaced.spineFix.after.width, 320);
        assert.equal(replaced.spineFix.after.height, 240);
        assert.equal(replaced.refreshed, true);
        assert.equal(refreshed, true);

        // replace rejects incompatible format (.json over .skel)
        const vJsonDir = path.join(h.tmpRoot, 'src3_json');
        const vJson = writeSpineSource(vJsonDir, 'flower', { ext: '.json' });
        await assert.rejects(
            () => h.ctx.handleCommand({
                action: 'import_spine',
                params: { packageName: 'SpinePkg', sourcePath: vJson.skelPath, folderPath: 'Flowers', conflictPolicy: 'replace' }
            }),
            err => err.code === 'incompatible_spine_format'
        );
    } finally { h.cleanup(); }
});

test('reload_package refreshes single package via ProjectRefreshEnd event, unloads assets and reports diffs', async () => {
    const h = createHarness();
    try {
        const srcDir = path.join(h.tmpRoot, 'src4');
        const { skelPath } = writeSpineSource(srcDir, 'base');
        await h.ctx.handleCommand({
            action: 'import_spine',
            params: { packageName: 'SpinePkg', sourcePath: skelPath }
        });
        h.clearUnloadedIds();

        // Simulate async ProjectRefreshStart -> add new item -> PackageReloaded -> ProjectRefreshEnd
        let asyncTrigger = null;
        h.setRefreshHook((app, pkgs) => {
            app.Dispatch('ProjectRefreshStart');
            asyncTrigger = () => {
                pkgs[0]._items.push({
                    id: 'ext99',
                    owner: pkgs[0],
                    type: 'image',
                    name: 'ExternalNew',
                    fileName: 'ExternalNew.png',
                    path: '/',
                    exported: true,
                    UnloadAsset() {}
                });
                app.Dispatch('PackageReloaded', pkgs[0]);
                app.Dispatch('ProjectRefreshEnd');
            };
        });

        const promise = h.ctx.handleCommand({
            action: 'reload_package',
            params: { packageName: 'SpinePkg', unloadAssets: true, timeoutMs: 3000 }
        });
        asyncTrigger();
        const result = await promise;
        assert.equal(result.scope, 'package');
        assert.equal(result.packageExists, true);
        assert.equal(result.refreshMode, 'async_event');
        assert.deepEqual(result.reloadedPackages, ['SpinePkg']);
        assert.equal(result.added.length, 1);
        assert.equal(result.added[0].id, 'ext99');
        assert.equal(result.removed.length, 0);
        assert.ok(result.unloadedAssetsCount >= 3);
    } finally { h.cleanup(); }
});

test('reload_package supports project scope, newly created disk package and rejects dirty/missing targets', async () => {
    const h = createHarness();
    try {
        // dirty document rejected
        h.setDirty(true);
        await assert.rejects(
            () => h.ctx.handleCommand({ action: 'reload_package', params: { packageName: 'SpinePkg' } }),
            err => err.code === 'document_dirty'
        );
        h.setDirty(false);

        // missing package rejected
        await assert.rejects(
            () => h.ctx.handleCommand({ action: 'reload_package', params: { packageName: 'DoesNotExist' } }),
            err => err.code === 'package_not_found'
        );

        // disk-only new package discovered on refresh
        const diskPkgDir = path.join(h.app.project.assetsPath, 'DiskNewPkg');
        fs.mkdirSync(diskPkgDir, { recursive: true });
        fs.writeFileSync(path.join(diskPkgDir, 'package.xml'), '<packageDescription id="pkg002"><resources/></packageDescription>', 'utf8');
        h.setRefreshHook((app, pkgs, createPkg) => {
            pkgs.push(createPkg('DiskNewPkg', 'pkg002'));
            app.Dispatch('ProjectRefreshEnd');
        });
        const discovered = await h.ctx.handleCommand({
            action: 'reload_package',
            params: { packageName: 'DiskNewPkg' }
        });
        assert.equal(discovered.packageExists, true);
        assert.equal(discovered.package.name, 'DiskNewPkg');
        assert.equal(discovered.refreshMode, 'sync_event');

        // project scope refresh
        h.setRefreshHook((app) => { app.Dispatch('ProjectRefreshEnd'); });
        const all = await h.ctx.handleCommand({ action: 'reload_package', params: {} });
        assert.equal(all.scope, 'project');
        assert.equal(all.packageCountAfter, 2);
    } finally { h.cleanup(); }
});

(async () => {
    let failed = 0;
    for (const [name, fn] of tests) {
        try {
            await fn();
            console.log('PASS', name);
        } catch (err) {
            failed++;
            console.error('FAIL', name, err);
        }
    }
    if (failed) process.exitCode = 1;
})();
