import { lazy, Suspense } from "react";
import { MainPage } from "@/pages/MainPage";
import { resolveContentPage } from "@/lib/pages";

/** 常见问题页整页按需加载：工具页首屏不需要它 */
const FaqPage = lazy(() =>
  import("@/pages/FaqPage").then((m) => ({ default: m.FaqPage }))
);

/** 三个格式介绍页共用同一个组件，同样按需加载 */
const FormatPage = lazy(() =>
  import("@/pages/FormatPage").then((m) => ({ default: m.FormatPage }))
);

/**
 * 站点按路径分派：`faq/` 走常见问题页，`formats/psd/`、`formats/cr2/`、
 * `file-signature/` 走格式介绍页，其余走工具页（与 nginx 的精确 location 一一对应）。
 */
function App() {
  const page = resolveContentPage();
  if (page === "faq") {
    return (
      <Suspense fallback={null}>
        <FaqPage />
      </Suspense>
    );
  }
  if (page === "psd" || page === "cr2" || page === "signature") {
    return (
      <Suspense fallback={null}>
        <FormatPage page={page} />
      </Suspense>
    );
  }
  return <MainPage />;
}

export default App;
