import { lazy, Suspense } from "react";
import { MainPage } from "@/pages/MainPage";
import { isFaqPath } from "@/lib/pages";

/** 常见问题页整页按需加载：工具页首屏不需要它 */
const FaqPage = lazy(() =>
  import("@/pages/FaqPage").then((m) => ({ default: m.FaqPage }))
);

/** 站点只有两个页面，按路径直接分派：`faq/` 走常见问题页，其余走工具页 */
function App() {
  if (isFaqPath()) {
    return (
      <Suspense fallback={null}>
        <FaqPage />
      </Suspense>
    );
  }
  return <MainPage />;
}

export default App;
