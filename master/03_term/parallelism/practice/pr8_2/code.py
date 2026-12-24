import sys
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
import networkx as nx
import numpy as np
from numba import set_num_threads
from scipy.sparse.csgraph import shortest_path
from scipy.spatial import Delaunay

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parent))
from pr8_1.code import parallel_jacobi


def floyd(graph, block):
    disk = isinstance(graph, np.memmap)
    d = graph if disk else graph.copy()
    n = len(d)
    step = None if disk else np.tile(np.arange(n), (n, 1))

    def update(i):
        rows = slice(i, i+block)
        for j in range(0, n, block):
            cols = slice(j, j+block)
            part = d[rows, cols]
            via = column[rows, None] + row[cols]
            if not disk:
                np.copyto(step[rows, cols], first[rows, None], where=via < part)
            np.minimum(part, via, out=part)

    with ThreadPoolExecutor(4) as pool:
        for k in range(n):
            row, column = d[k].copy(), d[:, k].copy()
            if not disk:
                first = step[:, k].copy()
            list(pool.map(update, range(0, n, block)))
    return d, step


def prim(g):
    tree = nx.Graph()
    used = {0}

    def cheapest(vertices):
        return min(((g[u][v]["weight"], u, v) for u in vertices
                    for v in g[u] if v not in used), default=(np.inf, -1, -1))

    with ThreadPoolExecutor(4) as pool:
        while len(used) < len(g):
            nodes = list(used)
            weight, u, v = min(pool.map(cheapest, [nodes[i::4] for i in range(4)]))
            if v == -1:
                raise ValueError("Граф несвязный")
            tree.add_edge(u, v, weight=weight)
            used.add(v)
    return tree


def connectivity(g):
    a = nx.to_numpy_array(g, weight=None)
    laplacian = np.diag(a.sum(axis=1)) - a
    value = parallel_jacobi(laplacian)[1]
    reference = np.linalg.eigvalsh(laplacian)[1]
    print(len(g.edges), value, reference)
    assert abs(value - reference) < 1e-8


if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rng = np.random.default_rng(42)
    for n in [100, 200, 400]:
        graph = rng.integers(1, 100, (n, n)).astype(float)
        np.fill_diagonal(graph, 0)
        start = perf_counter()
        d, _ = floyd(graph, n//4)
        middle = perf_counter()
        expected = shortest_path(graph, method="FW")
        print(n, middle-start, perf_counter()-middle)
        np.testing.assert_array_equal(d, expected)

    points = rng.random((50, 2))
    g = nx.empty_graph(50)
    for i, j, k in Delaunay(points).simplices.tolist():
        for u, v in [(i,j), (j,k), (k,i)]:
            g.add_edge(u, v, weight=np.linalg.norm(points[u]-points[v]))
    tree = prim(g)
    assert nx.is_tree(tree) and nx.check_planarity(g)[0]
    assert np.isclose(tree.size(weight="weight"), nx.minimum_spanning_tree(g).size(weight="weight"))
    print(len(g.edges), tree.size(weight="weight"))
    plt.figure(figsize=(8, 7))
    nx.draw_networkx_edges(g, points, edge_color="lightgray", width=1)
    nx.draw_networkx_edges(tree, points, edge_color="red", width=2.7)
    nx.draw_networkx_nodes(g, points, node_color="royalblue", node_size=38)
    plt.axis("equal")
    plt.savefig(folder / "mst.png", bbox_inches="tight")
    plt.close()

    graph = nx.to_numpy_array(g, nonedge=np.inf)
    np.fill_diagonal(graph, 0)
    d, step = floyd(graph, 13)
    path = [0]
    while path[-1] != 49:
        path.append(int(step[path[-1], 49]))
    assert not tree.has_edge(0, 49)
    assert np.isclose(nx.path_weight(g, path, "weight"), d[0,49])
    print(path, d[0,49])
    print(nx.shortest_path(tree, 0, 49), nx.shortest_path_length(tree, 0, 49, weight="weight"))

    with tempfile.TemporaryDirectory() as tmp:
        disk = np.memmap(Path(tmp)/"graph", dtype=float, mode="w+", shape=(10, 10))
        disk[:] = rng.integers(1, 100, (10, 10))
        np.fill_diagonal(disk, 0)
        expected = shortest_path(disk, method="FW")
        result, _ = floyd(disk, 4)
        np.testing.assert_allclose(result, expected)

    set_num_threads(4)
    for network in [tree, g, nx.path_graph(50), nx.cycle_graph(50)]:
        connectivity(network)
