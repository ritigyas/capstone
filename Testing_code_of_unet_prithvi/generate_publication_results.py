"""Generate audit-ready figures and tables from saved test evaluations.

Inputs are existing trained-checkpoint evaluation outputs, training histories,
and georeferenced Punjab prediction rasters. This script does not train models.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "publication_results"
OUT.mkdir(parents=True, exist_ok=True)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rasterio

    u224 = load_json(ROOT / "outputs/recomputed_test_evaluation/unet_224/unet_test_metrics.json")
    u384 = load_json(ROOT / "outputs/recomputed_test_evaluation/unet/unet_test_metrics.json")
    p224 = load_json(ROOT / "outputs/recomputed_test_evaluation/prithvi_224/prithvi_test_metrics.json")
    saved_p = load_json(ROOT / "outputs/prithvi_logs/test_results.json")
    pchip = pd.read_csv(ROOT / "outputs/recomputed_test_evaluation/prithvi_224/prithvi_per_chip_metrics.csv")
    uchip = pd.read_csv(ROOT / "outputs/recomputed_test_evaluation/unet_224/unet_per_chip_metrics.csv")
    common = uchip.merge(pchip, on="chip_id", suffixes=("_unet", "_prithvi"), validate="one_to_one")
    if len(common) != 90 or u224["chips_evaluated"] != p224["chips_evaluated"]:
        raise RuntimeError(f"Matched test evaluation expected 90 chips; got {len(common)}")
    if u224["valid_pixels"] != p224["valid_pixels"]:
        raise RuntimeError("U-Net and Prithvi did not evaluate the same valid 224x224 label pixels")
    if abs(p224["flood_iou"] - saved_p["IoU_flood"]) > 1e-8:
        raise RuntimeError("Recomputed Prithvi result did not match the saved test metric record")

    # Paired bootstrap over chips; never resample individual correlated pixels.
    rng = np.random.default_rng(42)
    n = len(common); iterations = 20000
    u_iou = common["flood_iou_unet"].to_numpy(); p_iou = common["flood_iou_prithvi"].to_numpy()
    u_f1 = common["flood_f1_unet"].to_numpy(); p_f1 = common["flood_f1_prithvi"].to_numpy()
    indices = rng.integers(0, n, size=(iterations, n))
    boot_u_iou = u_iou[indices].mean(axis=1)
    boot_p_iou = p_iou[indices].mean(axis=1)
    boot_u_f1 = u_f1[indices].mean(axis=1)
    boot_p_f1 = p_f1[indices].mean(axis=1)
    diff_iou = (p_iou[indices] - u_iou[indices]).mean(axis=1)
    diff_f1 = (p_f1[indices] - u_f1[indices]).mean(axis=1)
    summary = {
        "evaluation": "90 shared Sen1Floods11 test chips; identical 224x224 deterministic center crop and valid label pixels; pixel-pooled confusion metrics; no test-time training or threshold tuning.",
        "checkpoint_paths": {"unet": u224["checkpoint"], "prithvi": p224["checkpoint"]},
        "test_split": u224["split"], "chips": n, "valid_pixels_per_model": u224["valid_pixels"],
        "labelled_flood_pixels": u224["FN"] + u224["TP"],
        "unet_224": {k: u224[k] for k in ["TN","FP","FN","TP","flood_iou","flood_f1","flood_precision","flood_recall","specificity","mean_iou","overall_accuracy"]},
        "prithvi_224": {k: p224[k] for k in ["TN","FP","FN","TP","flood_iou","flood_f1","flood_precision","flood_recall","specificity","mean_iou","overall_accuracy"]},
        "unet_configured_384_crop_sensitivity": {k: u384[k] for k in ["valid_pixels","flood_iou","flood_f1","flood_precision","flood_recall","mean_iou","overall_accuracy"]},
        "prithvi_reproduced_saved_metrics": True,
        "chip_bootstrap_95pct_ci": {
            "mean_flood_iou_unet": {"estimate":float(np.mean(u_iou)),"lower_95":float(np.quantile(boot_u_iou,.025)),"upper_95":float(np.quantile(boot_u_iou,.975))},
            "mean_flood_iou_prithvi": {"estimate":float(np.mean(p_iou)),"lower_95":float(np.quantile(boot_p_iou,.025)),"upper_95":float(np.quantile(boot_p_iou,.975))},
            "mean_flood_f1_unet": {"estimate":float(np.mean(u_f1)),"lower_95":float(np.quantile(boot_u_f1,.025)),"upper_95":float(np.quantile(boot_u_f1,.975))},
            "mean_flood_f1_prithvi": {"estimate":float(np.mean(p_f1)),"lower_95":float(np.quantile(boot_p_f1,.025)),"upper_95":float(np.quantile(boot_p_f1,.975))},
            "prithvi_minus_unet_mean_flood_iou": {"estimate":float(np.mean(p_iou-u_iou)),"lower_95":float(np.quantile(diff_iou,.025)),"upper_95":float(np.quantile(diff_iou,.975))},
            "prithvi_minus_unet_mean_flood_f1": {"estimate":float(np.mean(p_f1-u_f1)),"lower_95":float(np.quantile(diff_f1,.025)),"upper_95":float(np.quantile(diff_f1,.975))},
            "interval_method": "Paired percentile bootstrap over the 90 chips, 20,000 resamples, seed 42; chips are the resampling unit.",
        },
        "scope_note": "The 224x224 matched-crop comparison uses the same test chips and spatial window. The U-Net's configured test crop is 384x384; its 384 result is separately reported as crop-size sensitivity. Punjab masks are external predictions without pixel-aligned reference labels.",
    }
    (OUT / "matched_test_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    common.to_csv(OUT / "matched_per_chip_metrics.csv", index=False)

    # Per-region (chip-prefix) metrics from summed confusion counts.
    common["region"] = common["chip_id"].str.split("_").str[0]
    regional=[]
    for region, group in common.groupby("region", sort=True):
        row={"region":region,"chips":len(group)}
        for model in ["unet","prithvi"]:
            tn=int(group[f"TN_{model}"].sum()); fp=int(group[f"FP_{model}"].sum())
            fn=int(group[f"FN_{model}"].sum()); tp=int(group[f"TP_{model}"].sum())
            div=lambda a,b:a/b if b else 0.0
            row.update({
                f"{model}_flood_iou":div(tp,tp+fp+fn),
                f"{model}_flood_f1":div(2*tp,2*tp+fp+fn),
                f"{model}_precision":div(tp,tp+fp),
                f"{model}_recall":div(tp,tp+fn),
                f"{model}_valid_pixels":tn+fp+fn+tp,
            })
        regional.append(row)
    pd.DataFrame(regional).to_csv(OUT / "region_stratified_test_metrics.csv", index=False)

    # Geographic heterogeneity chart; each bar is pixel-pooled within a region.
    # Small regional chip counts are printed because these are descriptive,
    # not independently powered regional generalization estimates.
    rdf = pd.DataFrame(regional).sort_values("region")
    rx = np.arange(len(rdf)); rw = .36
    fig, ax = plt.subplots(figsize=(10.8, 5.2))
    rb1 = ax.bar(rx-rw/2, rdf.unet_flood_iou*100, rw, label="U-Net / Sentinel-1", color="#3576A8")
    rb2 = ax.bar(rx+rw/2, rdf.prithvi_flood_iou*100, rw, label="Prithvi / Sentinel-2", color="#248B83")
    ax.set_xticks(rx, [f"{r}\n(n={n})" for r,n in zip(rdf.region,rdf.chips)], rotation=0)
    ax.set_ylim(0, 105); ax.set_ylabel("Pixel-pooled flood IoU (%)")
    ax.set_title("Held-out flood IoU by test-chip region")
    ax.legend(frameon=False, ncols=2, loc="upper left"); ax.grid(axis="y", alpha=.2)
    fig.text(.5,.012,"Regional estimates are descriptive; chip counts are small and geographic samples may be correlated.",ha="center",fontsize=8)
    fig.tight_layout(rect=(0,.04,1,1)); fig.savefig(OUT/"regional_flood_iou.png",dpi=300); plt.close(fig)

    # Grouped pixel-pooled test metrics on the matched 224x224 evaluation window.
    metrics=[("Flood IoU","flood_iou"),("Flood F1","flood_f1"),("Precision","flood_precision"),("Recall","flood_recall"),("Overall accuracy","overall_accuracy")]
    x=np.arange(len(metrics)); width=.36
    fig,ax=plt.subplots(figsize=(10.2,5.1))
    ub=[u224[k]*100 for _,k in metrics]; pb=[p224[k]*100 for _,k in metrics]
    b1=ax.bar(x-width/2,ub,width,label="U-Net / Sentinel-1",color="#3576A8")
    b2=ax.bar(x+width/2,pb,width,label="Prithvi / Sentinel-2",color="#248B83")
    ax.set_xticks(x,[n for n,_ in metrics]); ax.set_ylim(0,105); ax.set_ylabel("Percent")
    ax.set_title("Held-out test performance on a matched 224 x 224 crop")
    ax.legend(frameon=False,ncols=2,loc="upper left"); ax.grid(axis="y",alpha=.2)
    for bars in [b1,b2]:
        for bar in bars: ax.text(bar.get_x()+bar.get_width()/2,bar.get_height()+1.1,f"{bar.get_height():.1f}",ha="center",fontsize=8)
    fig.text(.5,.012,"90 shared chips; 4,026,882 valid label pixels per model. Test set was not used for threshold tuning.",ha="center",fontsize=8)
    fig.tight_layout(rect=(0,.04,1,1)); fig.savefig(OUT/"matched_test_metrics.png",dpi=300); plt.close(fig)

    # Per-chip paired IoU and F1 distribution/scatter.
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.8))
    axes[0].scatter(u_iou,p_iou,s=23,alpha=.72,color="#247F83",edgecolor="white",linewidth=.35)
    axes[0].plot([0,1],[0,1],"--",color="#777",linewidth=1)
    axes[0].set(xlim=(0,1),ylim=(0,1),xlabel="U-Net flood IoU per chip",ylabel="Prithvi flood IoU per chip",title="Paired IoU across the 90 test chips")
    axes[0].grid(alpha=.18)
    axes[1].boxplot([u_iou,p_iou,u_f1,p_f1],tick_labels=["U-Net\nIoU","Prithvi\nIoU","U-Net\nF1","Prithvi\nF1"],showmeans=True,patch_artist=True,
                   boxprops={"facecolor":"#D7E7F2"},medianprops={"color":"#18365D","linewidth":1.6})
    axes[1].set_ylim(0,1); axes[1].set_ylabel("Per-chip score"); axes[1].set_title("Per-chip score distribution"); axes[1].grid(axis="y",alpha=.18)
    fig.tight_layout(); fig.savefig(OUT/"paired_chip_scores.png",dpi=300); plt.close(fig)

    # Confusion matrices shown both as counts and reference-row percentages.
    cms=[np.array(u224["confusion_matrix_rows_reference_columns_prediction"]),np.array(p224["confusion_matrix_rows_reference_columns_prediction"])]
    fig,axes=plt.subplots(1,2,figsize=(10.2,4.5))
    for ax,cm,title in zip(axes,cms,["U-Net / Sentinel-1","Prithvi / Sentinel-2"]):
        row=cm.sum(axis=1,keepdims=True); norm=np.divide(cm,row,out=np.zeros_like(cm,dtype=float),where=row!=0)*100
        im=ax.imshow(norm,cmap="Blues",vmin=0,vmax=100)
        ax.set_xticks([0,1],["Non-flood","Flood"]); ax.set_yticks([0,1],["Non-flood","Flood"])
        ax.set_xlabel("Predicted"); ax.set_ylabel("Reference"); ax.set_title(title)
        for i in range(2):
            for j in range(2): ax.text(j,i,f"{norm[i,j]:.1f}%\n(n={cm[i,j]:,})",ha="center",va="center",color="white" if norm[i,j]>50 else "#18324A",fontsize=9)
    fig.subplots_adjust(right=.88,wspace=.42)
    cax=fig.add_axes([.91,.2,.025,.6]); fig.colorbar(im,cax=cax,label="Percent of reference class")
    fig.suptitle("Row-normalized confusion matrices with raw pixel counts",y=.98)
    fig.subplots_adjust(left=.1,right=.88,bottom=.14,top=.85,wspace=.4)
    fig.savefig(OUT/"matched_confusion_matrices.png",dpi=300,bbox_inches="tight"); plt.close(fig)

    # Training curves from saved training histories; model selection uses validation mIoU.
    h_u=load_json(ROOT/"outputs/unet_logs/history.json"); h_p=load_json(ROOT/"outputs/prithvi_logs/history.json")
    fig,axes=plt.subplots(1,2,figsize=(11.4,4.7))
    for hist,label,color in [(h_u,"U-Net","#3576A8"),(h_p,"Prithvi","#248B83")]:
        epochs=[r["epoch"] for r in hist]
        for split,style in [("train","--"),("val","-")]:
            vals=[r[split]["mIoU"] for r in hist]
            axes[0].plot(epochs,vals,marker="o",markersize=3,linestyle=style,color=color,alpha=.75,label=f"{label} {split}")
        best=max(hist,key=lambda r:r["val"]["mIoU"])
        axes[0].scatter([best["epoch"]],[best["val"]["mIoU"]],s=65,marker="*",color=color,zorder=4)
        axes[0].annotate(f"best {best['epoch']}",(best["epoch"],best["val"]["mIoU"]),xytext=(3,7),textcoords="offset points",fontsize=7,color=color)
        axes[1].plot(epochs,[r["val"]["loss"] for r in hist],marker="o",markersize=3,color=color,label=label)
    axes[0].set(title="Recorded training and validation mIoU",xlabel="Epoch",ylabel="mIoU",ylim=(0,1)); axes[0].legend(frameon=False,ncols=2,fontsize=8); axes[0].grid(alpha=.2)
    axes[1].set(title="Validation loss",xlabel="Epoch",ylabel="Loss"); axes[1].legend(frameon=False); axes[1].grid(alpha=.2)
    fig.tight_layout(); fig.savefig(OUT/"training_validation_curves.png",dpi=300); plt.close(fig)

    # Punjab prediction masks: same dimensions and affine transform for each model
    # within district, so pixelwise agreement is computable on the stored grid.
    district_rows=[]
    fig,axes=plt.subplots(2,3,figsize=(12,8))
    from rasterio.enums import Resampling
    for r,district in enumerate(["Amritsar","Gurdaspur"]):
        fn_u=ROOT/f"punjab_results/01_Raw_Prediction_GeoTIFF/{district}_UNet_S1_prediction.tif"
        fn_p=ROOT/f"punjab_results/01_Raw_Prediction_GeoTIFF/{district}_Prithvi_S2_prediction.tif"
        with rasterio.open(fn_u) as su, rasterio.open(fn_p) as sp:
            if (su.width,su.height,su.transform,su.crs)!=(sp.width,sp.height,sp.transform,sp.crs):
                raise RuntimeError(f"Stored {district} model rasters are not on the same grid")
            # The source GeoTIFFs encode nodata=0, which conflicts with the
            # binary non-flood class. Therefore these shares use all stored
            # grid cells and the ambiguity is disclosed in metadata/captions.
            inter=union=ut=pt=total=0
            for _, window in su.block_windows(1):
                u=su.read(1,window=window); q=sp.read(1,window=window)
                uv=u==1; pv=q==1
                inter+=int(np.count_nonzero(uv&pv)); union+=int(np.count_nonzero(uv|pv))
                ut+=int(uv.sum()); pt+=int(pv.sum()); total+=int(u.size)
            row={"district":district,"grid_pixels":total,"grid_resolution_m":abs(su.transform.a),
                 "unet_flood_pixels":ut,"unet_full_grid_share":ut/total,
                 "prithvi_flood_pixels":pt,"prithvi_full_grid_share":pt/total,
                 "shared_flood_pixels":inter,"union_flood_pixels":union,
                 "inter_model_iou":inter/union if union else 0.0,
                 "inter_model_dice":2*inter/(ut+pt) if ut+pt else 0.0,
                 "unet_nodata_value":su.nodata,"prithvi_nodata_value":sp.nodata,
                 "valid_data_note":"Both masks store nodata=0, the same value as non-flood; full-grid shares include all pixels and cannot isolate valid-data footprint from dry pixels."}
            district_rows.append(row)
            height=min(1400,su.height); width=min(1400,su.width)
            u=su.read(1,out_shape=(height,width),resampling=Resampling.nearest)
            q=sp.read(1,out_shape=(height,width),resampling=Resampling.nearest)
            axes[r,0].imshow(u,cmap="Blues",vmin=0,vmax=1); axes[r,0].set_title(f"{district}: U-Net")
            axes[r,1].imshow(q,cmap="Blues",vmin=0,vmax=1); axes[r,1].set_title("Prithvi")
            # 0 neither, 1 both, 2 U-Net-only, 3 Prithvi-only
            uv=u==1; pv=q==1
            agreement=np.zeros(u.shape,dtype=np.uint8)
            agreement[uv&pv]=1; agreement[uv&~pv]=2; agreement[~uv&pv]=3
            from matplotlib.colors import ListedColormap
            axes[r,2].imshow(agreement,cmap=ListedColormap(["#F3F5F7","#20A39E","#D1495B","#F4A261"]),vmin=0,vmax=3)
            axes[r,2].set_title(f"Agreement | IoU {row['inter_model_iou']:.1%}")
            for ax in axes[r]: ax.axis("off")
    fig.suptitle("Punjab 2025 predictions and model agreement on the stored raster grid\nNot an accuracy comparison: no pixel-aligned independent label raster",fontsize=12)
    fig.tight_layout(rect=(0,0,1,.94)); fig.savefig(OUT/"punjab_prediction_agreement.png",dpi=240); plt.close(fig)
    (OUT/"punjab_mask_agreement.json").write_text(json.dumps(district_rows,indent=2),encoding="utf-8")
    pd.DataFrame(district_rows).to_csv(OUT/"punjab_mask_agreement.csv",index=False)

    print(json.dumps({"summary":summary,"regions":regional,"punjab_masks":district_rows},indent=2))


if __name__ == "__main__":
    main()
