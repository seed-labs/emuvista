"""导入 Overpass JSON，补全建筑和地表描述，生成宿舍和教室。"""

import argparse
import hashlib
import json
import os
import sys
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emuvista.services.EmuVistaSim.plugins import osm
from emuvista.services.EmuVistaSim.plugins.osm.enrichment import (
    PROMPT,
    SURFACE_PROMPT,
    apply_profiles,
    building_inputs,
    collect_predictions,
    parse_profiles,
    parse_surface_descriptions,
    surface_inputs,
)
from emuvista.services.EmuVistaSim.world.map_objects import (
    Classroom,
    Dormitory,
    Surface,
)
from emuvista.services.EmuVistaSim.world.map_objects.assets import read_object
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

DEFAULT_ENV = HERE / ".env"
MAX_REPAIRS = 2


def first_coordinate(elements):
    """按输入顺序取第一个可用于地图投影的坐标。"""
    for element in elements:
        for part in chain((element,), element.get("members", ())):
            for point in chain((part,), part.get("geometry", ())):
                if not point:
                    continue
                lat, lon = point.get("lat"), point.get("lon")
                if (type(lat) in (int, float) and -90 < lat < 90
                        and type(lon) in (int, float) and -180 <= lon <= 180):
                    return lat, lon
    raise ValueError("找不到有效的地图坐标，请检查 Overpass 数据是否使用 out geom; 导出。")


def settings(env_file):
    if env_file is None and DEFAULT_ENV.is_file():
        env_file = DEFAULT_ENV
    config = {}
    if env_file:
        if not env_file.is_file():
            raise ValueError(f"找不到配置文件 {env_file}")
        try:
            from dotenv import dotenv_values
        except ImportError:
            python = ROOT / ".venv/bin/python"
            if python.is_file() and Path(sys.executable) != python:
                os.execv(python, [str(python), *sys.argv])
            raise ValueError("读取 .env 需要 python-dotenv，请安装仓库 requirements.txt 中的依赖。") from None
        config = dotenv_values(env_file, interpolate=False)
    config.update(os.environ)
    names = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")
    values = [(config.get(name) or "").strip() for name in names]
    if not all(values):
        raise ValueError("请通过环境变量或 --env-file 设置 LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY。")
    return values


def write_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        temp.write_text(content, encoding="utf-8")
        if path.exists():
            temp.chmod(path.stat().st_mode & 0o777)
        temp.replace(path)


def complete(url, key, payload):
    request = Request(url, data=payload, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}",
    })
    try:
        with urlopen(request, timeout=180) as response:
            result = json.load(response)
    except HTTPError as error:
        raise ValueError(f"模型接口 HTTP {error.code}，请检查配置和服务状态。") from None
    return result["choices"][0]["message"]["content"]


def model_payload(model, prompt, region, group, batch):
    context = json.dumps({"region": region, group: batch}, ensure_ascii=False)
    return json.dumps({
        "model": model, "temperature": 0, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": context}],
    }, ensure_ascii=False).encode()


def request_batches(inputs, env_file, batch_size, cache, *, region, group, label, prompt, parse):
    if not inputs:
        return {}
    url, model, key = settings(env_file)
    url = url.rstrip("/") + "/chat/completions"
    ids = list(inputs)
    results = {}
    for start in range(0, len(ids), batch_size):
        batch = {i: inputs[i] for i in ids[start:start + batch_size]}
        # Keep the original request as the cache key, even when a repair is needed.
        payload = model_payload(model, prompt, region, group, batch)
        digest = hashlib.sha256(url.encode() + payload).hexdigest()
        path = cache / f"{digest}.json"
        cached = path.is_file()
        print(f"{label} {start + 1}–{start + len(batch)}/{len(ids)} · {'缓存' if cached else model}", flush=True)
        content = path.read_text(encoding="utf-8") if cached else complete(url, key, payload)
        accepted = {}
        pending = collect_predictions(group, batch, content, accepted)
        repairs = 0
        while pending:
            missing = "；".join(f"{i} {','.join(item.get('missing', ['description']))}"
                               for i, item in pending.items())
            if repairs >= MAX_REPAIRS:
                raise ValueError(f"{label}补问 {repairs} 次后仍缺少有效字段：{missing}")
            repairs += 1
            print(f"{label} 补问 {repairs}/{MAX_REPAIRS} · {missing}", flush=True)
            instruction = ("逐项填写每栋建筑 missing 中的所有字段，不重复 existing。即使信息有限，也请根据已有属性做合理估计。"
                           if group == "buildings" else "逐项返回每个地表 ID 对应的中文描述字符串。")
            repair_prompt = f"{prompt}\n第 {repairs} 次补问。上次回答有遗漏或格式错误。{instruction}"
            reply = complete(url, key, model_payload(model, repair_prompt, region, group, pending))
            pending = collect_predictions(group, pending, reply, accepted)
        content = json.dumps(accepted, ensure_ascii=False)
        results.update(parse(batch, content))
        if not cached or repairs:
            write_atomic(path, content)
    return results


def process(data, region, env_file, batch_size, cache):
    profiles = request_batches(building_inputs(data["elements"]), env_file, batch_size, cache,
                               region=region, group="buildings", label="建筑", prompt=PROMPT, parse=parse_profiles)
    apply_profiles(data["elements"], profiles)
    return len(profiles)


def describe_surfaces(world, elements, region, env_file, batch_size):
    surfaces = world.ground_surfaces or []
    descriptions = request_batches(surface_inputs(surfaces, elements), env_file, batch_size, HERE / ".runtime/surfaces",
                                   region=region, group="surfaces", label="地表", prompt=SURFACE_PROMPT,
                                   parse=parse_surface_descriptions)
    for surface in surfaces:
        if surface.id in descriptions:
            surface.description = descriptions[surface.id]
    return len(descriptions)


def setup_entrances(world: WorldMap, buildings) -> None:
    """补齐室外入口，保留手工设置的门。入口是模拟交互点。"""
    nav = world.navigation
    used = {b.entrance for b in world.all_buildings if b.entrance is not None}
    for building in buildings:
        if building.entrance is not None:
            continue
        outline = building.outline_xy()
        shape = Surface(building.id, "building", outline)
        xs, ys = zip(*outline)
        left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)

        def score(point, shape=shape):
            road_distance = min((r.distance_to(point, round_caps=True) for r in world.roads), default=0)
            return shape.distance_to(point) + road_distance

        # 寻路按轴对齐包围盒避障。若相邻建筑遮挡了整圈候选点，再向外找。
        for offset in range(1, 33):
            candidates = []
            for t in (0.5, 0.2, 0.8):
                x = round(left + t * (right - left))
                y = round(bottom + t * (top - bottom))
                candidates.extend([(round(left) - offset, y, 0), (round(right) + offset, y, 0),
                                   (x, round(bottom) - offset, 0), (x, round(top) + offset, 0)])
            free = (p for p in candidates if p not in used and nav.free(p[:2]))
            for point in sorted(free, key=score):
                if nav.route(world.player.position, point):
                    building.entrance = point
                    used.add(point)
                    break
            if building.entrance is not None:
                break
        else:
            raise ValueError(f"{building.name} 周围没有可达入口，请手工指定。")


def setup_dormitories(world: WorldMap):
    """根据 OSM 和模型补全的用途、层数及地图轮廓，生成无人入住的模拟宿舍。"""
    dorms = []
    for building in world.all_buildings:
        profile = building.building_profile or {}
        if profile.get("building_type") != "dormitory" or not building.footprint:
            continue
        dorms.append(building)
        if building.rooms:
            continue
        # 仿真规模控制在每层 12 间以内，一楼为公共空间留出约三分之一。
        area = Surface(building.id, "building", building.outline_xy()).area
        typical = max(1, min(12, round(area / 50)))
        counts = [max(1, round(typical * 2 / 3))] + [typical] * (profile["levels"] - 1)
        dorm = Dormitory(building)
        dorm.generate_rooms(rooms_per_floor=counts, beds_per_room=4)
        for name in ("大厅", "宿管室", "洗衣房"):
            dorm.add_room(name, floor=1)
    if dorms:
        setup_entrances(world, dorms)
    return len(dorms)


def setup_classrooms(world: WorldMap, plans: dict | None = None):
    """默认按楼名识别空教学楼，也可显式指定建筑 ID 或唯一楼名。"""
    if plans is None or plans.keys() & Classroom.PLAN_FIELDS:
        # OSM 的 university 也包括院系办公楼、科研楼等。
        defaults = plans or {}
        plans = {
            b.id: defaults for b in world.all_buildings
            if not b.rooms and ("教学楼" in b.name or "教学大楼" in b.name)
        }
        if defaults and not plans:
            raise ValueError("没有可套用模板的空教学楼。请在生成底图时传入 --classrooms，或按建筑 ID 指定教室。")
    selected = []
    for building, plan in teaching_buildings(world, plans):
        if not isinstance(plan, dict) or plan.keys() - Classroom.PLAN_FIELDS:
            raise ValueError(f"{building.name} 的配置只能包含 rooms_per_floor、rooms、seats 和 teacher。")
        try:
            Classroom(building).generate_rooms(**plan)
        except ValueError as exc:
            raise ValueError(f"{building.name}：{exc}") from exc
        selected.append(building)
    return selected


def teaching_buildings(world: WorldMap, plans: dict):
    """按 ID 或唯一楼名定位建筑，拒绝同一栋楼的重复配置。"""
    selected = set()
    for key, plan in plans.items():
        building = world.building(key)
        if building is None:
            matches = [b for b in world.all_buildings if b.name == key]
            if not matches:
                raise ValueError(f"找不到教学楼 {key!r}，请检查建筑 ID 或名称。")
            if len(matches) > 1:
                raise ValueError(f"有多栋建筑名为 {key!r}，请改用建筑 ID：{', '.join(b.id for b in matches)}")
            building = matches[0]
        if building.id in selected:
            raise ValueError(f"{building.name} 的教室配置重复。")
        selected.add(building.id)
        yield building, plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", help="地图名称")
    parser.add_argument("--input", required=True, type=Path, help="本地 Overpass JSON（out geom）")
    parser.add_argument("--classrooms", type=Path, help="通用教学楼模板或按建筑 ID、楼名指定的教室配置 JSON")
    parser.add_argument("--output", "--map", type=Path, default=HERE / "map.json")
    parser.add_argument("--region", help="给模型的区域背景，自定义数据默认使用 --name")
    parser.add_argument("--batch-size", type=int, default=8, help="每批建筑或地表的数量，默认 %(default)s")
    parser.add_argument("--env-file", type=Path, help="默认读取脚本目录的 .env，同名环境变量优先")
    args = parser.parse_args()
    args.output = args.output.expanduser().resolve()
    if args.batch_size < 1:
        parser.error("--batch-size 必须为正整数。")
    source = args.input.expanduser().resolve()
    if args.output == source or (args.classrooms and args.output == args.classrooms.resolve()):
        parser.error("地图输出路径不能指向输入文件。")
    if args.output.is_dir():
        parser.error("--output 请指定地图文件路径。")
    region = args.region or args.name or ""
    try:
        classrooms = read_object(args.classrooms) if args.classrooms else None
        data = osm.read_overpass(source)
        lat, lon = first_coordinate(data["elements"])
        area = osm.LocalMap(lat, lon)
        name = args.name or f"街区 {lat}, {lon}"
        print(f"地图原点取首个有效坐标（{lat}, {lon}）。", flush=True)
        count = process(data, region, args.env_file, args.batch_size, HERE / ".runtime/buildings")
        world = osm.build_map(data["elements"], area, name)
        surface_count = describe_surfaces(world, data["elements"], region, args.env_file, args.batch_size)
        dorm_count = setup_dormitories(world)
        teaching_buildings = setup_classrooms(world, classrooms)
        if teaching_buildings:
            setup_entrances(world, teaching_buildings)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as directory:
            staged = Path(directory) / args.output.name
            world.save(staged)
            staged.replace(args.output)
    except (ValueError, OSError, KeyError, IndexError, TypeError) as error:
        parser.exit(1, f"地图生成失败：{error}\n")
    if count or surface_count:
        print(f"已补全 {count} 条建筑记录、{surface_count} 条地表描述。")
    print(f"{world.name} · {len(world.roads)} 段道路，{len(world.buildings)} 条建筑记录，{dorm_count} 栋宿舍，"
          f"{len(teaching_buildings)} 栋教学楼，{len(world.sites or [])} 处场所范围，"
          f"{len(world.ground_surfaces)} 块地表 → {args.output}")
    print("© OpenStreetMap contributors · ODbL 1.0 · https://www.openstreetmap.org/copyright")


if __name__ == "__main__":
    main()
