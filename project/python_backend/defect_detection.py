import torch
import torchvision.transforms as transforms
import cv2
import numpy as np
from ml.models.defect_model import DefectDetectionModel
from ml.config import DEFECT_TYPES

class DefectDetector:
    def __init__(self):
        self.model = DefectDetectionModel()
        self.transform = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            ),
            transforms.RandomAdjustSharpness(sharpness_factor=1.5, p=0.5),
            transforms.RandomAutocontrast(p=0.3)
        ])
        
    def detect(self, image):
        # Convert to numpy for OpenCV processing
        img_np = np.array(image)
        
        # Extract features using classical CV
        cv_features = self._extract_cv_features(img_np)
        
        # ML model prediction
        image_tensor = self.transform(image).unsqueeze(0)
        with torch.no_grad():
            outputs = self.model(image_tensor)
            probabilities = torch.softmax(outputs, dim=1)
        
        # Combine ML and CV results
        return self._process_outputs(probabilities[0], cv_features)
    
    def _extract_cv_features(self, image):
        features = {}
        
        # Convert to grayscale
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        
        for defect_type, config in DEFECT_TYPES.items():
            if defect_type == "short_circuit":
                # Detect connected components
                _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
                areas = stats[1:, cv2.CC_STAT_AREA]
                features[defect_type] = any(config["min_area"] <= a <= config["max_area"] for a in areas)
                
            elif defect_type == "trace_width_variation":
                # Edge detection for trace width analysis
                edges = cv2.Canny(gray, 100, 200)
                contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                widths = [cv2.arcLength(cnt, True) for cnt in contours]
                features[defect_type] = any(config["min_width"] <= w <= config["max_width"] for w in widths)
                
            elif defect_type == "surface_contamination":
                # Texture analysis
                blur = cv2.GaussianBlur(gray, (5, 5), 0)
                texture = cv2.Laplacian(blur, cv2.CV_64F).var()
                features[defect_type] = texture > config["texture_threshold"]
                
            elif defect_type == "layer_misalignment":
                # Edge detection for alignment check
                edges = cv2.Canny(gray, 50, 150)
                lines = cv2.HoughLinesP(edges, 1, np.pi/180, 50, minLineLength=100, maxLineGap=10)
                if lines is not None:
                    angles = [np.arctan2(y2-y1, x2-x1) for line in lines for x1,y1,x2,y2 in line]
                    angle_diff = max(angles) - min(angles)
                    features[defect_type] = angle_diff > np.radians(config["max_offset"])
                else:
                    features[defect_type] = False
                
            elif defect_type == "component_damage":
                # Contour analysis for damage detection
                edges = cv2.Canny(gray, config["edge_intensity"], config["edge_intensity"]*2)
                contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if contours:
                    damage_ratio = sum(cv2.contourArea(c) for c in contours) / (gray.shape[0] * gray.shape[1])
                    features[defect_type] = damage_ratio > config["damage_area_ratio"]
                else:
                    features[defect_type] = False
        
        return features
    
    def _process_outputs(self, probabilities, cv_features):
            defects = []
            probs = torch.softmax(probabilities, dim=0)  # Apply softmax here
            
            for i, (defect_type, config) in enumerate(DEFECT_TYPES.items()):
                ml_prob = float(probs[i])
                cv_prob = 1.0 if cv_features[defect_type] else 0.0
                
                combined_prob = 0.7 * ml_prob + 0.3 * cv_prob
                
                if combined_prob > config["threshold"]:
                    defects.append({
                        "type": defect_type,
                        "confidence": combined_prob,
                        "severity": self._determine_severity(combined_prob, config)
                    })
            
            return defects
    
    def _determine_severity(self, confidence, config):
        if confidence >= config["critical_threshold"]:
            return "Critical"
        elif confidence >= config["threshold"]:
            return "Moderate"
        return "Minor"