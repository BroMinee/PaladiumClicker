import { XPCalculator } from "@/components/xp-calculator/calculator.client";
import { constants } from "@/lib/constants";
import { DeprecatedOverlay } from "@/components/shared/deprecated-overlay";
import { ClickableLink } from "@/components/ui/clickable-link";

/**
 * Generate Metadata
 */
export function generateMetadata() {
  const title = "PalaTracker | Calculateur d'xp Java";
  const description = "Renseignez votre pseudo Paladium et le métier que vous souhaitez xp pour obtenir des quantités à farmer pour atteindre le niveau souhaité.";
  const image = `https://palatracker.bromine.fr${constants.imgPathProfile}JobsIcon/Mineur.webp`;
  return {
    title,
    description,
    openGraph: {
      title,
      description,
      images: [{ url: image, width: 256, height: 256 }],
    },
  };
}

/**
 * XP Calculator Java page.
 */
export default function XpCalculatorPage() {
  return (
    <DeprecatedOverlay
      title="Calculateur Java déprécié"
      description="Avec la V13 et la refonte des métiers, ce calculateur d'xp n'est plus d'actualité. Le contenu ci-dessous ne correspond plus au fonctionnement actuel des métiers."
      alternative={{ href: "/xp-calculator/bedrock", label: "Utiliser le calculateur Bedrock" }}
      extra={
        <p>
          {"Si tu souhaites coder une nouvelle version de ce calculateur, le projet est open source : n'hésite pas à contribuer sur le "}
          <ClickableLink href={constants.githubUrl} className="inline-block font-semibold text-primary underline">
            GitHub
          </ClickableLink>
          {" !"}
        </p>
      }
    >
      <XPCalculator />
    </DeprecatedOverlay>
  );
}