import alibaba from '../assets/provider-icons/alibaba.png';
import anthropic from '../assets/provider-icons/anthropic.png';
import bigmodel from '../assets/provider-icons/bigmodel.svg';
import deepseek from '../assets/provider-icons/deepseek.png';
import kimi from '../assets/provider-icons/kimi.png';
import mimo from '../assets/provider-icons/mimo.png';
import minimax from '../assets/provider-icons/minimax.png';
import opencodeDark from '../assets/provider-icons/opencode-dark.svg';
import opencodeLight from '../assets/provider-icons/opencode-light.svg';
import openai from '../assets/provider-icons/openai.png';
import openrouterDark from '../assets/provider-icons/openrouter-dark.svg';
import openrouterLight from '../assets/provider-icons/openrouter-light.svg';
import siliconflow from '../assets/provider-icons/siliconflow.png';
import stepfun from '../assets/provider-icons/stepfun.png';
import tencent from '../assets/provider-icons/tencent.png';
import volcengine from '../assets/provider-icons/volcengine.png';
import xai from '../assets/provider-icons/xai.png';
import zai from '../assets/provider-icons/zai.png';
import type { ModelProviderLogo } from '../lib/modelProviders';
import { Icon } from './Icon';

// 来源与许可见 assets/provider-icons/sources.json。
// 带 dark 的是官方给深色背景准备的版本，按主题用 CSS 切换（见 provider-picker.css）。
const LOGOS: Record<ModelProviderLogo, { light: string; dark?: string }> = {
  alibaba: { light: alibaba },
  anthropic: { light: anthropic },
  bigmodel: { light: bigmodel },
  deepseek: { light: deepseek },
  kimi: { light: kimi },
  mimo: { light: mimo },
  minimax: { light: minimax },
  opencode: { light: opencodeLight, dark: opencodeDark },
  openai: { light: openai },
  openrouter: { light: openrouterLight, dark: openrouterDark },
  siliconflow: { light: siliconflow },
  stepfun: { light: stepfun },
  tencent: { light: tencent },
  volcengine: { light: volcengine },
  xai: { light: xai },
  zai: { light: zai },
};

export function ProviderLogo({ logo }: { logo: ModelProviderLogo | null }) {
  const source = logo ? LOGOS[logo] : null;
  if (!source) {
    return <span className="provider-logo provider-logo--placeholder" aria-hidden="true"><Icon name="bot" /></span>;
  }
  return (
    <span className="provider-logo" aria-hidden="true">
      <img className={source.dark ? 'provider-logo__light' : undefined} src={source.light} alt="" draggable={false} />
      {source.dark && <img className="provider-logo__dark" src={source.dark} alt="" draggable={false} />}
    </span>
  );
}
